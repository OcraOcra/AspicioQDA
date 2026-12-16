"""The main window of the first vertical slice (Stages 5.3 and 5.4): intentionally simple, Spanish labels.

All project work runs on the ``SessionWorker`` thread; this window (GUI thread only) submits immutable requests and
applies the replies. Active document, quotation, code and author are identified by their ids (stored in item data),
never by display names. After each successful change the affected views are reloaded through application queries.

**Request lifecycle (Stage 5.4).** Every request is tracked from submission to reply: *queued*, *running* (the worker
announced it), then *completed* or *failed*; a reply the window no longer applies is also marked *discarded*
(``request_log`` keeps the transitions, content-free). Requests that change the project (create, open, close, import,
quotation, code, coding, authors) are exclusive: while one is pending, every action that would start another change is
disabled and refused, so repeated clicks cannot submit the same change twice. Reads stay possible (switching documents
or codes). A busy indicator says, in Spanish, what is running and how many requests wait behind it.

**Stale replies.** Each reply is matched to its request id. Requests belong to a *project generation*, which changes
when a project is opened, created or closed; a reply from an earlier generation never touches the window. Within a
generation, a document is shown only from the most recent request for it, quotations only for the document and
revision on screen, coded quotations only for the selected code.

**Highlights and navigation.** Quotations of the displayed revision are highlighted with ``ExtraSelection``s built
from their stored anchors (quotation id, revision id, text hash, code-point range) through the binding's
``PositionMap``; nothing is re-anchored or recomputed from text, and the document text is never modified. Overlapping
quotations each get their own highlight; the selected one is drawn last and stronger. Selecting a quotation in the
list moves the cursor to it and scrolls it into view. A document whose display is not faithful (see
``text_bridge``) gets no highlights and no navigation. The document view always shows its vertical scroll bar
(disabled for short texts), so the viewport width does not change when a long document replaces a short one; otherwise
the bar would appear after the target was scrolled to, re-wrap the text and leave the target out of view (Stage 6a).

**Coding feedback.** Creating a quotation and applying a code are separate changes (separate transactions). When
"create quotation and apply code" is used and the code application fails, the quotation stays saved and the message
says it remains uncoded; retrying applies the code to that existing quotation (it is never created again).

**Coded quotations and coding correction (Stage 5.7).** Each quotation in the document list shows its codes in export
order (code name, code id, coding id) or "Sin c\u00f3digo". Activating a coded quotation (double-click or Enter, or
"Ir a la cita") shows its own document and selects it by id, so the usual navigation checks its stored revision and
range; only the latest navigation request counts, and a load that was overtaken is discarded. "Quitar c\u00f3digo"
unlinks one code from the selected quotation after an explicit confirmation (choosing the code first when there are
several); cancelling submits nothing, and a failure is reported, never retried.

**Codebook (Stage 5.8).** "C\u00f3digos" is a tree (``code_tree.CodeTree``) in hierarchy order; labels name each
code's colour in words. "Nuevo subc\u00f3digo", "Editar c\u00f3digo" (name, description, colour) and "Mover c\u00f3digo"
(another parent or the root) send the window's view of the code, so a stale edit is refused; after a change the tree
(keeping the selection), the coded quotations and the displayed quotations' code names reload. Codes that are not
codable cannot be applied.

**Retrieval by code (Stage 6b).** The "Citas codificadas" panel lists the quotations of the selected code
(``app.retrieval.retrieve_by_code``): each distinct quotation once, with the matching codings marked as direct or
as a subcode (with its path below the selected code) and the counts above the list. "Incluir subc\u00f3digos"
(off by default, session state only, reset when the project closes) adds the codings of every descendant code; a
damaged code hierarchy refuses the retrieval (nothing partial is shown). **Strict latest request wins:** every
retrieval request gets the next number of a per-panel sequence, and anything that clears or resets the panel (a new
selection, the toggle, a failed tree load, a project closure) advances it too; a reply, success or error, is applied
only if it is the reply to the newest request of that sequence **and** the selected code and the toggle still equal
the request's. Once a newer request exists an older reply cannot change the list, the counts, the banner or the
selection, even when its code and toggle happen to be the current ones. Navigation, removal of a coding and the
highlights work as before.

**Retrieval filter (Stage A9.2c1).** "Filtrar citas..." narrows the panel to the quotations whose document passes a
``RetrievalFilter`` (documents, groups, attributes; ``ui.filter_dialog.RetrievalFilterDialog``); "Quitar filtros de
citas" removes it. The criteria are session state of this window only (never stored): they start empty, survive a
change of the selected code, and are reset when the project closes or another one opens. They are independent of the
filter of the **Documentos** navigator and never copied from it. The dialog is offered the options of one
``LoadRetrievalFilterOptions`` reply (its own request sequence: only the newest reply opens it) and the criteria current
when that reply arrives. With empty criteria the panel uses ``LoadCodeRetrieval`` exactly as before; with criteria it
submits ``LoadFilteredCodeRetrieval`` under the same ``_retrieval_seq``. A reply is applied only if it answers the
newest request **and** the selected code, the toggle and the criteria still equal the request's, success or error.
A failed filtered retrieval clears the list and says so; it never falls back to unfiltered results while the filter is
shown as active. The counts shown are the result's own (never recounted from the rows).

**Retrieval filter and metadata changes (Stage A9.2c2).** A *successful* change that can alter what the filter lets
through (a document imported, a group created, edited, given other members or deleted, an attribute created, edited
or deleted, a document's attribute values saved) invalidates the panel at once (the list and counts are cleared and the
summary says it is updating) and asks again for the options (``_retrieval_options_seq``). Cancelled, unchanged and
failed changes ask for nothing. The options reply, if it still answers the newest options request of the same project
generation, is used to reconcile the criteria with ``RetrievalFilter.restricted_to``: a document, group or attribute
that is gone is removed **explicitly** (the banner names it; a renamed one keeps its id; a selected value nobody holds
any more stays selected). The retrieval is then asked for **once** for the accepted criteria, and nothing is
asked for while the options are awaited. An emptied filter says so and then shows the unfiltered retrieval. A failed
options request never prunes anything: the criteria stay, the list stays cleared and the filter is shown as failed.
A change that arrives while the dialog is open is dealt with once the dialog closes (what the person accepted is
reconciled before it is applied). The navigator filter is not read or written by any of this.

**Retrieval panel in a narrow column (Stage A9.2e).** Presentation only; every text, count and request is unchanged.
The title is never cut (its width is rounded up). While a filter is active the heading's summary and the counts are
each **one line**: when the whole sentence does not fit, the painted text is a short abridgement (``Filtro activo``;
the quotations and the documents as ``Citas: 2 de 14``, ``Documentos: 1 de 6``), while ``text()``, the tooltip and the
accessible name stay the whole sentence, so every figure remains available to assistive technology and tests.
The named heading previews one criterion; its accessible description and tooltip contain the full criteria.
Without a filter the counts are the Stage 6b wrapped text, exactly as before.

**Retrieval details (Stage A9.2f).** "Detalles de la recuperaci\u00f3n\u2026" (in the **Filtros** menu and in the menu
of the coded quotations, so also from the keyboard Menu key) opens a read-only window with the whole summary sentence,
the selected criteria by name and the whole counts sentence, so a keyboard-only person never depends on a tooltip. It
reads the window's current retrieval-filter options and labels. It asks for nothing, counts
nothing and changes nothing. Unavailable or stale names are withheld. It shows updating, failed, empty and
unfiltered retrievals as what they are; and it closes itself when the retrieval changes under it (it never shows an
obsolete result). Escape closes it and the focus returns to where it was.

**Export of the shown retrieval (Stage A9.4).** "Exportar citas mostradas..." (last entry of the **Filtros** menu and of
the list's menu) exports what the panel shows. The window keeps ``_retrieval_shown``: the result that produced the
panel (``shown_retrieval``), set when a reply is applied and cleared by everything that clears the panel (a new
selection, the toggle, new criteria, a failed or refused retrieval, a project closure). The command is enabled only
while it is set, so nothing loading, updating or failed can be exported. The export request carries it; the worker
reads the retrieval again in one transaction and refuses the export unless it equals what was shown (nothing is
written, the panel is asked for again). An empty shown result says so and asks for no destination; cancelling the
destination dialog submits nothing.

**Retrieval in the centre tab (Stage A9.6).** The "Citas codificadas" panel lives in a single non-closable tab in the
centre ``QTabWidget`` (``centerTabs``) alongside the "Documento" viewer tab, so the document context stays one click
away and the single-submitter, single-FIFO-worker ordering assumption (A9.5) remains intact. Selecting a code loads its
coded quotations in the background without leaving the document tab; activating a code (Enter, double-click or "Ver
citas codificadas") or clicking the tab shows the retrieval tab, while selecting a document or navigating to a quotation
(Enter, double-click or "Ir a la cita") switches back to the document tab.

**Closing.** Once the window starts closing, no new request is accepted. The worker finishes the operation in progress
(never interrupted or terminated), closes the project on its own thread (releasing the lock) and ends; meanwhile the
window keeps repainting and says it is closing.
"""

import contextlib
import html
import math
from collections.abc import Callable
from dataclasses import dataclass
from functools import cmp_to_key
from pathlib import Path
from typing import Final, Literal, Protocol

from PySide6.QtCore import QCollator, QEvent, QEventLoop, QLocale, QObject, QPoint, QRectF, QSize, Qt
from PySide6.QtGui import (
    QAccessibilityHints,
    QAction,
    QCloseEvent,
    QColor,
    QCursor,
    QFocusEvent,
    QFontMetrics,
    QFontMetricsF,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPainter,
    QPaintEvent,
    QPalette,
    QShortcut,
    QStyleHints,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractScrollArea,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QToolBar,
    QToolButton,
    QToolTip,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from aspicioqda.app.attributes import (
    AttributeChange,
    AttributeDefinition,
    AttributeDeletion,
    AttributeValueRow,
    DocumentAttributes,
    DocumentValuesChange,
)
from aspicioqda.app.commands import (
    CodeChange,
    CodeDeletion,
    CodeDeletionImpact,
    DocumentDeletion,
    DocumentDeletionImpact,
    ImportReport,
    QuotationCommentChange,
    QuotationDeletion,
    QuotationDeletionImpact,
)
from aspicioqda.app.comparative import ComparativeRetrieval
from aspicioqda.app.comparative_export import ShownComparison, shown_comparison
from aspicioqda.app.context import QuotationContext
from aspicioqda.app.document_filters import DocumentFilterOptions, FilteredDocuments, ambiguous_values, include_selected
from aspicioqda.app.groups import DocumentGroupView, GroupChange, GroupDeletion, MembershipChange
from aspicioqda.app.memos import (
    CodeEvidence,
    CodeMemoLink,
    DocumentEvidence,
    DocumentMemoLink,
    MemoChange,
    MemoDeletion,
    MemoDetail,
    MemoLinkResult,
    MemoLinkView,
    MemoSummary,
    MemoTarget,
    MemoUnlinkResult,
    QuotationEvidence,
    QuotationMemoLink,
)
from aspicioqda.app.queries import AuthorView, CodeNode, DocumentSummary, QuotationView
from aspicioqda.app.retrieval import CodeRetrieval, FilteredRetrieval, MatchedCoding, MatchKind, RetrievalFilterOptions
from aspicioqda.app.retrieval_export import ShownRetrieval, shown_retrieval
from aspicioqda.app.search import SearchHit, SearchResults
from aspicioqda.app.search_export import ShownSearch, shown_search
from aspicioqda.app.session import BackupSummary
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.comparative import (
    AttributeComparison,
    ComparativeQuery,
    GroupComparison,
    check_comparative_values,
)
from aspicioqda.domain.document_filter import EMPTY_FILTER, DocumentFilter
from aspicioqda.domain.errors import ValidationError
from aspicioqda.domain.ids import AttributeId, AuthorId, CodeId, DocumentGroupId, DocumentId, MemoId, QuotationId
from aspicioqda.domain.offsets import CpRange, InvalidRangeError, U16Range
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER, RetrievalFilter, check_retrieval_values
from aspicioqda.domain.search import DEFAULT_SEARCH_LIMIT, SearchQuery
from aspicioqda.interchange.codebook import CodebookSummary, EmptyCodebook
from aspicioqda.interchange.coded_quotations import ExportFormat, ExportSummary, NothingToExport
from aspicioqda.interchange.comparative_export import ComparativeExportSummary, NothingToExportComparison
from aspicioqda.interchange.memo_export import MemoExportSummary, NothingToExportMemos
from aspicioqda.interchange.refi_export import RefiExportSummary
from aspicioqda.interchange.retrieval_export import NothingRetrieved, RetrievalExportSummary
from aspicioqda.interchange.search_export import NothingToExportSearch, SearchExportSummary
from aspicioqda.text.errors import PositionError
from aspicioqda.text.search import fold_query_text
from aspicioqda.ui import accessibility, messages, theme
from aspicioqda.ui.attribute_dialogs import AttributeFormDialog, DocumentAttributesDialog
from aspicioqda.ui.backup_dialog import BackupSelectionDialog
from aspicioqda.ui.code_picker import CodePick, CodePickerDialog
from aspicioqda.ui.code_tree import CodeEditDialog, CodeTree
from aspicioqda.ui.coding_controller import CodingController, quotation_preview
from aspicioqda.ui.comparison_dialog import ComparisonDialog
from aspicioqda.ui.comparison_panel import ComparisonPanel
from aspicioqda.ui.context_dialog import ContextDialog
from aspicioqda.ui.context_preview import ContextPreview, ContextPreviewState
from aspicioqda.ui.document_list import DocumentList
from aspicioqda.ui.filter_dialog import (
    DocumentFilterDialog,
    ElidedLabel,
    RetrievalFilterDialog,
    retrieval_document_disambiguation,
    sorted_by_name,
)
from aspicioqda.ui.group_dialogs import GroupFormDialog, GroupMembersDialog
from aspicioqda.ui.layout_utils import fit_dialog_to_screen, scaled_px
from aspicioqda.ui.licenses_dialog import LicensesDialog, load_logo_icon
from aspicioqda.ui.memo_dialogs import (
    MemoLinkDialog,
    QuotationCommentDialog,
    TargetMemoAction,
    TargetMemosDialog,
    UnsavedMemoChoice,
)
from aspicioqda.ui.memos_panel import MemosPanel
from aspicioqda.ui.quotation_highlights import (
    QuotationTextView,
    random_pastel_color,
    tokens_for_palette,
)
from aspicioqda.ui.quotation_popover import PopoverCodeItem, QuotationCodesPopover, popover_position
from aspicioqda.ui.refi_report_dialog import RefiExportReportDialog
from aspicioqda.ui.search_panel import SearchPanel
from aspicioqda.ui.text_bridge import DisplayedDocument
from aspicioqda.ui.worker import (
    AddAuthor,
    ApplyCode,
    CloseProject,
    CreateAttribute,
    CreateCode,
    CreateGroup,
    CreateMemo,
    CreateProject,
    CreateQuotation,
    DeleteAttribute,
    DeleteCode,
    DeleteDocument,
    DeleteGroup,
    DeleteMemo,
    DeleteQuotation,
    DocumentLoaded,
    EditAttribute,
    EditCode,
    EditGroup,
    EditMemo,
    EditQuotationComment,
    ErrorInfo,
    ExportCodebook,
    ExportComparison,
    ExportMemos,
    ExportRefiQda,
    ExportResults,
    ExportRetrieval,
    ExportSearchResults,
    ImportDocument,
    LinkMemo,
    LoadAttributes,
    LoadAuthors,
    LoadBackups,
    LoadCodeDeletionImpact,
    LoadCodeRetrieval,
    LoadCodes,
    LoadComparativeRetrieval,
    LoadDocument,
    LoadDocumentAttributes,
    LoadDocumentDeletionImpact,
    LoadDocuments,
    LoadFilteredCodeRetrieval,
    LoadFilteredDocuments,
    LoadFilterOptions,
    LoadGroups,
    LoadMemo,
    LoadMemoLinkOptions,
    LoadMemos,
    LoadMemosForTarget,
    LoadQuotationContext,
    LoadQuotationDeletionImpact,
    LoadQuotations,
    LoadRetrievalFilterOptions,
    LoadSearchResults,
    MemoLinkOptions,
    MigrateAndOpenProject,
    MigrationNeeded,
    MoveCode,
    OpenProject,
    ProjectOpened,
    ProjectRestored,
    RemoveCoding,
    Reply,
    Request,
    ResolveMemoEvidence,
    RestoreBackup,
    SelectAuthor,
    SessionWorker,
    SetDocumentAttributes,
    SetGroupMembers,
    UnlinkMemo,
)

ID_ROLE = Qt.ItemDataRole.UserRole
QUOTATION_COLOR_ROLE = Qt.ItemDataRole.UserRole + 2

type RequestState = Literal["queued", "running", "completed", "failed", "discarded"]
#: The state of the document filter (Stage A7.6): ``none`` (nothing restricts the list), ``pending`` (criteria are set
#: and their answer is on its way), ``ready`` (the answer for the current criteria is shown) or ``failed``.
type FilterState = Literal["none", "pending", "ready", "failed"]
#: The state of the retrieval filter of "Citas codificadas" (Stage A9.2c1); it only matters while criteria are set:
#: ``ready`` (nothing is pending and nothing failed), ``pending`` (the filtered retrieval is on its way) or ``failed``.
type RetrievalFilterState = Literal["ready", "pending", "failed", "unavailable"]
#: A success handler; returning ``False`` means the reply was stale and not applied (logged as discarded).
type SuccessHandler = Callable[[object], bool | None]

#: Requests that change the project or the session, or write a file; only one may be pending at a time.
CHANGES: Final = (
    CreateProject,
    OpenProject,
    MigrateAndOpenProject,
    CloseProject,
    RestoreBackup,
    ImportDocument,
    CreateQuotation,
    CreateCode,
    EditCode,
    MoveCode,
    ApplyCode,
    RemoveCoding,
    DeleteCode,
    DeleteQuotation,
    DeleteDocument,
    AddAuthor,
    SelectAuthor,
    ExportResults,
    ExportRetrieval,
    ExportCodebook,
    ExportMemos,
    ExportSearchResults,
    ExportComparison,
    ExportRefiQda,
    CreateGroup,
    EditGroup,
    SetGroupMembers,
    DeleteGroup,
    CreateAttribute,
    EditAttribute,
    DeleteAttribute,
    SetDocumentAttributes,
    CreateMemo,
    EditMemo,
    DeleteMemo,
    LinkMemo,
    UnlinkMemo,
    EditQuotationComment,
)
#: Requests that start or end a project generation; their replies are always applied.
LIFECYCLE: Final = (CreateProject, OpenProject, MigrateAndOpenProject, CloseProject, RestoreBackup)

HIGHLIGHT: Final = theme.HIGHLIGHT
HIGHLIGHT_SELECTED: Final = theme.HIGHLIGHT_SELECTED
HIGHLIGHT_SEARCH: Final = theme.HIGHLIGHT_SEARCH


def _fitted_text(metrics: QFontMetrics, whole: str, abridged: str, width: int) -> str:
    """What one line of ``width`` pixels shows (Stage A9.2e): ``whole`` when it fits, else ``abridged`` (``whole`` when
    there is none), elided on the right when even that is too long."""
    width = max(width, 0)
    fits = not abridged or metrics.horizontalAdvance(whole) <= width
    return metrics.elidedText(whole if fits else abridged, Qt.TextElideMode.ElideRight, width)


class _StatusLabel(ElidedLabel):
    """A label of the window's header row (the project status and the busy indicator; Stage A9.3c3.2).

    Its text is elided and never a *minimum* width (the base class), so a status text can never make the window wider.
    It still asks for the width of its text as the *preferred* width, rounded up, and tells its layout whenever the text
    changes: without that the layout would keep the width of the previous text and a new busy message would be painted
    cut to a few letters although there is room."""

    def __init__(self, text: str = "") -> None:
        super().__init__(text, natural=True)

    def sizeHint(self) -> QSize:  # Qt override
        return QSize(math.ceil(QFontMetricsF(self.font()).horizontalAdvance(self.text())) + 1, self.height())

    def setText(self, text: str) -> None:  # Qt override
        super().setText(text)
        self.updateGeometry()


class _AbridgedLabel(ElidedLabel):
    """An ``ElidedLabel`` for the heading row of the retrieval panel (Stage A9.2e).

    * ``text()`` (also the tooltip and the accessible name, set by ``set_content``) stays the whole sentence; when it
      does not fit, what is *painted* is the abridged text that ``set_abridged`` gave, so a short state word is never
      cut in the middle (``Filtro activo: 1 ...`` before).
    * A natural-width label asks for its text's width **rounded up** (the base class truncates a fractional advance,
      which made ``elidedText`` cut the last letter of a title that had exactly the width it asked for)."""

    def __init__(self, text: str = "", *, natural: bool = False) -> None:
        super().__init__(text, natural=natural)
        self._abridged = ""

    def set_abridged(self, text: str, abridged: str, full: str) -> None:
        """Hold ``text``, show ``abridged`` where ``text`` does not fit, and describe it as ``full``."""
        self.set_content(text, "", full)
        self._abridged = abridged
        self.update()

    def sizeHint(self) -> QSize:  # Qt override
        if not self._natural:
            return super().sizeHint()
        return QSize(math.ceil(QFontMetricsF(self.font()).horizontalAdvance(self.text())) + 1, self.height())

    def shown_text(self) -> str:
        return _fitted_text(self.fontMetrics(), self.text(), self._abridged, self.contentsRect().width())


class _CountsLabel(QLabel):
    """The result counts under "Citas codificadas".

    Without a filter it is the label it always was: the whole text, wrapped (Stage 6b, unchanged). With a filter
    (Stage A9.2e) the whole text is far too long for the narrow column: the label is then **one line** of constant
    height that shows the abridged counts, and the whole text stays ``text()``, the tooltip and the accessible name, so
    no figure is lost for assistive technology. It never asks for width."""

    def __init__(self) -> None:
        super().__init__("")
        self.setObjectName("codedCounts")
        self.setProperty(accessibility.NONREDUNDANT_LABEL_PROPERTY, True)
        self.setProperty(accessibility.FALLBACK_NAME_PROPERTY, messages.CODED_COUNTS_ACCESSIBLE)
        accessibility.ensure_accessible_factory()
        self.setWordWrap(True)
        self._abridged = ""

    def show_counts(self, text: str, abridged: str = "") -> None:
        """Show ``text`` wrapped (no ``abridged``), or one line of ``abridged`` described in full by ``text``."""
        self._abridged = abridged
        self.setWordWrap(not abridged)  # also tells the layouts whether the height depends on the width
        self.setText(text)
        self.setToolTip(text if abridged else "")
        self.setAccessibleName(text if abridged else "")
        self.updateGeometry()
        self.update()

    def _one_line(self) -> int:
        return QLabel.sizeHint(self).height()  # the height of one line of the label's own text

    def sizeHint(self) -> QSize:  # Qt override
        return QSize(0, self._one_line()) if self._abridged else super().sizeHint()

    def minimumSizeHint(self) -> QSize:  # Qt override
        return QSize(0, self._one_line()) if self._abridged else super().minimumSizeHint()

    def shown_text(self) -> str:
        """The text as painted now: the whole text, wrapped, without a filter; with one, its single line (the whole
        text only when it fits)."""
        if not self._abridged:
            return self.text()
        return _fitted_text(self.fontMetrics(), self.text(), self._abridged, self.contentsRect().width())

    def paintEvent(self, event: QPaintEvent) -> None:  # Qt override
        if not self._abridged:
            super().paintEvent(event)
            return
        painter = QPainter(self)
        self.style().drawItemText(
            painter,
            self.contentsRect(),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            self.palette(),
            self.isEnabled(),
            self.shown_text(),
            QPalette.ColorRole.WindowText,
        )


class _RetrievalDetailsDialog(QDialog):
    """The retrieval details (Stage A9.2f): read-only text a keyboard can reach and scroll, and **Cerrar**.

    The text has the focus when the window opens (arrows and Page Up/Down scroll it, Ctrl+A and Ctrl+C copy it), Tab
    goes to **Cerrar**, Escape closes. It shows what it was given and nothing else; the main window closes it when the
    retrieval changes."""

    def __init__(self, parent: QWidget, title: str, text: str) -> None:
        super().__init__(parent)
        self.setObjectName("retrievalDetailsDialog")
        self.setWindowTitle(title)
        self.setAccessibleName(title)
        self.setModal(True)
        self.text = QPlainTextEdit(text)
        self.text.setObjectName("retrievalDetailsText")
        self.text.setReadOnly(True)
        self.text.setTabChangesFocus(True)
        self.text.setAccessibleName(title)
        self.text.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.close_button = QPushButton(messages.RETRIEVAL_DETAILS_CLOSE)
        self.close_button.setObjectName("retrievalDetailsClose")
        self.close_button.setAccessibleName(messages.RETRIEVAL_DETAILS_CLOSE)
        self.close_button.setDefault(True)
        self.close_button.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.close_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.text, 1)
        layout.addLayout(row)
        self.setTabOrder(self.text, self.close_button)
        fit_dialog_to_screen(self, QSize(560, 320), minimum=QSize(360, 200))
        self.text.setFocus()


class _FixedHintLabel(QLabel):
    """One-line hint label that updates its fixed height when font or style changes (Stage A13.3)."""

    def changeEvent(self, event: QEvent) -> None:  # Qt override
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.FontChange,
            QEvent.Type.ApplicationFontChange,
            QEvent.Type.StyleChange,
        ):
            self.setFixedHeight(self.fontMetrics().height() + 4)
            self.updateGeometry()


class Prompts(Protocol):
    """Where the window asks the user for input (replaced in tests)."""

    def new_project(self, parent: QWidget) -> tuple[Path, str, str] | None: ...

    def open_project(self, parent: QWidget) -> Path | None: ...

    def import_document(self, parent: QWidget) -> Path | None: ...

    def code_name(self, parent: QWidget) -> str | None: ...

    def author_name(self, parent: QWidget) -> str | None: ...

    def confirm_migration(self, parent: QWidget, text: str) -> bool:
        """The explicit consent before an older project is migrated (Stage A7.2c); ``False`` changes nothing."""
        ...

    def choose_backup_restore(self, parent: QWidget, backups: tuple[BackupSummary, ...]) -> str | None:
        """Generated file name of the backup to restore, or ``None`` to cancel (Tier A1)."""
        ...

    def confirm_restore_backup(self, parent: QWidget, text: str) -> bool:
        """The explicit confirmation before overwriting the project with a backup; ``False`` changes nothing."""
        ...

    def export_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None: ...

    def group_form(self, parent: QWidget, title: str, name: str, description: str) -> tuple[str, str] | None:
        """Name and description of a group (new or edited; Stage A7.3), or ``None`` to cancel."""
        ...

    def choose_group_members(
        self, parent: QWidget, group_name: str, labels: tuple[str, ...], checked: frozenset[int]
    ) -> frozenset[int] | None:
        """The documents of a group as indices into ``labels``, or ``None`` to cancel."""
        ...

    def confirm_group_action(self, parent: QWidget, title: str, text: str, accept_label: str) -> bool:
        """The explicit confirmation before a destructive group change; ``False`` cancels (nothing changes)."""
        ...

    def attribute_form(
        self, parent: QWidget, title: str, name: str, description: str, value_type: AttributeType | None
    ) -> tuple[str, str, AttributeType] | None:
        """Name, description and type of an attribute (Stage A7.4), or ``None`` to cancel. ``value_type`` is ``None``
        only for a new attribute (the type can be chosen); for an existing one it is shown and cannot be changed."""
        ...

    def edit_document_attributes(
        self, parent: QWidget, document_name: str, rows: tuple[AttributeValueRow, ...]
    ) -> dict[AttributeId, str | None] | None:
        """The value of every attribute of a document after editing (``None`` = no value), or ``None`` to cancel."""
        ...

    def confirm_attribute_action(self, parent: QWidget, title: str, text: str, accept_label: str) -> bool:
        """The explicit confirmation before deleting an attribute; ``False`` cancels (nothing changes)."""
        ...

    def choose_document_filter(
        self, parent: QWidget, options: DocumentFilterOptions, current: DocumentFilter
    ) -> DocumentFilter | None:
        """The document filter chosen from ``options`` (Stage A7.6; ``current`` is what is checked at first), or
        ``None`` to cancel."""
        ...

    def choose_retrieval_filter(
        self, parent: QWidget, options: RetrievalFilterOptions, current: RetrievalFilter
    ) -> RetrievalFilter | None:
        """The retrieval filter chosen from ``options`` (Stage A9.2c1; ``current`` is what is checked at first), or
        ``None`` to cancel."""
        ...

    def show_retrieval_details(self, parent: QWidget, title: str, text: str) -> None:
        """Show the retrieval details as read-only text until the person closes it (Stage A9.2f)."""
        ...

    def choose_coding(self, parent: QWidget, labels: tuple[str, ...], current: int) -> int | None:
        """Which of the quotation's codings to remove: an index into ``labels``, or ``None`` to cancel."""
        ...

    def confirm_removal(self, parent: QWidget, text: str) -> bool:
        """The explicit confirmation before a coding is removed; ``False`` cancels (nothing changes)."""
        ...

    def confirm_deletion_action(self, parent: QWidget, title: str, text: str, accept_label: str) -> bool:
        """The explicit confirmation before deleting a code, quotation, document or memo; ``False`` cancels."""
        ...

    def choose_code(
        self, parent: QWidget, nodes: tuple[CodeNode, ...], recent_ids: tuple[CodeId, ...]
    ) -> CodePick | None:
        """The Ctrl+K type-ahead code picker (existing code or a new name), or ``None`` to cancel."""
        ...

    def edit_code(
        self, parent: QWidget, name: str, description: str, color: str | None
    ) -> tuple[str, str, str | None] | None:
        """New name, description and colour (``None``: no colour) of a code, or ``None`` to cancel (Stage 5.8)."""
        ...

    def choose_parent(self, parent: QWidget, labels: tuple[str, ...], current: int) -> int | None:
        """The new parent for "Mover c\u00f3digo": an index into ``labels`` (0 is the root), or ``None`` to cancel."""
        ...

    def codebook_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None:
        """Where and in which format to export the codebook (Stage 5.9), or ``None`` to cancel."""
        ...

    def retrieval_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None:
        """Where and in which format to export the shown retrieval (Stage A9.4), or ``None`` to cancel."""
        ...

    def memo_export_destination(self, parent: QWidget, *, single: bool) -> Path | None:
        """Where to export one memo or all memos as Markdown (Stage A12.3), or ``None`` to cancel."""
        ...

    def search_export_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None:
        """Where and in which format (XLSX/CSV/MD) to export KWIC search results (Stage A12.3), or ``None``."""
        ...

    def comparative_export_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None:
        """Where and in which format (XLSX/CSV/MD) to export comparative retrieval (Stage A12.3), or ``None``."""
        ...

    def refi_export_destination(self, parent: QWidget) -> Path | None:
        """Where to export the REFI-QDA ``.qdpx`` package (Stage A12.3), or ``None`` to cancel."""
        ...

    def show_refi_export_report(self, parent: QWidget, title: str, text: str, summary: RefiExportSummary) -> None:
        """Show the modal read-only REFI-QDA export warnings/omissions report (Stage A12.3)."""
        ...

    def confirm_unsaved_memo(self, parent: QWidget) -> UnsavedMemoChoice:
        """Ask how to handle unsaved memo edits: ``save``, ``discard`` or ``cancel`` (Stage A8.3)."""
        ...

    def confirm_memo_action(self, parent: QWidget, title: str, text: str, accept_label: str) -> bool:
        """Explicit confirmation before deleting a memo or removing a link (Stage A8.3)."""
        ...

    def choose_memo_link(
        self, parent: QWidget, options: MemoLinkOptions, already_linked: frozenset[MemoTarget]
    ) -> MemoTarget | None:
        """Target entity chosen to link to the current memo, or ``None`` to cancel (Stage A8.3)."""
        ...

    def show_target_memos(
        self,
        parent: QWidget,
        target_caption: str,
        linked_memos: tuple[MemoSummary, ...],
        all_memos: tuple[MemoSummary, ...],
    ) -> TargetMemoAction | None:
        """Contextual memos dialog for one document, code or quotation (Stage A8.3)."""
        ...

    def edit_quotation_comment(self, parent: QWidget, view: QuotationView) -> str | None:
        """Verbatim short comment edited for ``view`` ("Comentario de la cita"), or ``None`` to cancel."""
        ...

    def configure_comparison(
        self,
        parent: QWidget,
        codes: tuple[CodeNode, ...],
        options: DocumentFilterOptions,
        current: ComparativeQuery | None,
        preselected_code_id: CodeId | None,
    ) -> ComparativeQuery | None:
        """Configure a comparative retrieval query (Stage A11.3), or ``None`` to cancel."""
        ...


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

    def author_name(self, parent: QWidget) -> str | None:
        name, ok = QInputDialog.getText(
            parent, "A\u00f1adir autor\u00eda", "Nombre que se registrar\u00e1 (no se verifica):"
        )
        return name if ok and name else None

    def confirm_migration(self, parent: QWidget, text: str) -> bool:
        box = QMessageBox(parent)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(messages.MIGRATION_TITLE)
        box.setText(text)
        migrate = box.addButton(messages.MIGRATION_ACCEPT, QMessageBox.ButtonRole.AcceptRole)
        decline = box.addButton(messages.MIGRATION_DECLINE, QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(decline)  # Enter alone never migrates
        box.setEscapeButton(decline)
        box.exec()
        return box.clickedButton() is migrate

    def choose_backup_restore(self, parent: QWidget, backups: tuple[BackupSummary, ...]) -> str | None:
        dialog = BackupSelectionDialog(parent, backups)
        try:
            return dialog.selected_file_name() if dialog.exec() == QDialog.DialogCode.Accepted else None
        finally:
            dialog.deleteLater()

    def confirm_restore_backup(self, parent: QWidget, text: str) -> bool:
        box = QMessageBox(parent)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(messages.RESTORE_CONFIRM_TITLE)
        box.setText(text)
        restore = box.addButton(messages.RESTORE_CONFIRM_ACCEPT, QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(messages.RESTORE_CANCEL, QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)  # Enter alone never overwrites the project
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is restore

    def export_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None:
        return self._export_destination(parent, messages.EXPORT_DIALOG_TITLE)

    def codebook_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None:
        return self._export_destination(parent, messages.CODEBOOK_DIALOG_TITLE)

    def retrieval_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None:
        return self._export_destination(parent, messages.RETRIEVAL_EXPORT_DIALOG_TITLE)

    def memo_export_destination(self, parent: QWidget, *, single: bool) -> Path | None:
        title = messages.MEMO_EXPORT_DIALOG_TITLE_SINGLE if single else messages.MEMO_EXPORT_DIALOG_TITLE_ALL
        path, _selected = QFileDialog.getSaveFileName(
            parent,
            title,
            "",
            MEMO_EXPORT_FILTERS,
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        return single_format_export_path(path, ".md") if path else None

    def search_export_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None:
        return self._tabular_export_destination(parent, messages.SEARCH_EXPORT_DIALOG_TITLE)

    def comparative_export_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None:
        return self._tabular_export_destination(parent, messages.COMPARISON_EXPORT_DIALOG_TITLE)

    def refi_export_destination(self, parent: QWidget) -> Path | None:
        path, _selected = QFileDialog.getSaveFileName(
            parent,
            messages.REFI_EXPORT_DIALOG_TITLE,
            "",
            REFI_EXPORT_FILTERS,
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        return single_format_export_path(path, ".qdpx") if path else None

    def show_refi_export_report(self, parent: QWidget, title: str, text: str, summary: RefiExportSummary) -> None:
        del summary
        dialog = RefiExportReportDialog(parent, title, text)
        if isinstance(parent, MainWindow):
            parent._refi_report_dialog = dialog
        try:
            dialog.exec()
        finally:
            if isinstance(parent, MainWindow) and parent._refi_report_dialog is dialog:
                parent._refi_report_dialog = None
        dialog.deleteLater()

    @staticmethod
    def _export_destination(parent: QWidget, title: str) -> tuple[Path, ExportFormat] | None:
        path, selected = QFileDialog.getSaveFileName(
            parent,
            title,
            "",
            EXPORT_FILTERS,
            options=QFileDialog.Option.DontConfirmOverwrite,  # an existing file is refused, never replaced
        )
        return export_choice(path, selected) if path else None

    @staticmethod
    def _tabular_export_destination(parent: QWidget, title: str) -> tuple[Path, ExportFormat] | None:
        path, selected = QFileDialog.getSaveFileName(
            parent,
            title,
            "",
            TABULAR_EXPORT_FILTERS,
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        return (
            export_choice(
                path,
                selected,
                allowed=TABULAR_EXPORT_FILTER_BY_FORMAT,
                default_format=ExportFormat.XLSX,
            )
            if path
            else None
        )

    def group_form(self, parent: QWidget, title: str, name: str, description: str) -> tuple[str, str] | None:
        dialog = GroupFormDialog(parent, title, name, description)
        return dialog.values() if dialog.exec() == QDialog.DialogCode.Accepted else None

    def choose_group_members(
        self, parent: QWidget, group_name: str, labels: tuple[str, ...], checked: frozenset[int]
    ) -> frozenset[int] | None:
        dialog = GroupMembersDialog(parent, group_name, labels, checked)
        return dialog.checked() if dialog.exec() == QDialog.DialogCode.Accepted else None

    def confirm_group_action(self, parent: QWidget, title: str, text: str, accept_label: str) -> bool:
        box = QMessageBox(parent)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(title)
        box.setText(text)
        accept = box.addButton(accept_label, QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)  # Enter alone never changes anything
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is accept

    def attribute_form(
        self, parent: QWidget, title: str, name: str, description: str, value_type: AttributeType | None
    ) -> tuple[str, str, AttributeType] | None:
        dialog = AttributeFormDialog(parent, title, name, description, value_type)
        return dialog.values() if dialog.exec() == QDialog.DialogCode.Accepted else None

    def edit_document_attributes(
        self, parent: QWidget, document_name: str, rows: tuple[AttributeValueRow, ...]
    ) -> dict[AttributeId, str | None] | None:
        dialog = DocumentAttributesDialog(parent, document_name, rows)
        return dialog.result_values() if dialog.exec() == QDialog.DialogCode.Accepted else None

    def confirm_attribute_action(self, parent: QWidget, title: str, text: str, accept_label: str) -> bool:
        return self.confirm_group_action(parent, title, text, accept_label)

    def choose_document_filter(
        self, parent: QWidget, options: DocumentFilterOptions, current: DocumentFilter
    ) -> DocumentFilter | None:
        dialog = DocumentFilterDialog(parent, options, current)
        return dialog.criteria() if dialog.exec() == QDialog.DialogCode.Accepted else None

    def choose_retrieval_filter(
        self, parent: QWidget, options: RetrievalFilterOptions, current: RetrievalFilter
    ) -> RetrievalFilter | None:
        return RetrievalFilterDialog.ask(parent, options, current)

    def show_retrieval_details(self, parent: QWidget, title: str, text: str) -> None:
        _RetrievalDetailsDialog(parent, title, text).exec()

    def choose_coding(self, parent: QWidget, labels: tuple[str, ...], current: int) -> int | None:
        label, ok = QInputDialog.getItem(
            parent, messages.REMOVE_CODING, messages.CHOOSE_CODING, list(labels), current, False
        )
        return labels.index(label) if ok and label in labels else None

    def confirm_removal(self, parent: QWidget, text: str) -> bool:
        box = QMessageBox(parent)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(messages.REMOVE_CODING)
        box.setText(text)
        remove = box.addButton(messages.REMOVE_CODING, QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)  # Enter alone never removes anything
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is remove

    def confirm_deletion_action(self, parent: QWidget, title: str, text: str, accept_label: str) -> bool:
        return self.confirm_group_action(parent, title, text, accept_label)

    def choose_code(
        self, parent: QWidget, nodes: tuple[CodeNode, ...], recent_ids: tuple[CodeId, ...]
    ) -> CodePick | None:
        dialog = CodePickerDialog(parent, nodes, recent_ids)
        return dialog.pick() if dialog.exec() == QDialog.DialogCode.Accepted else None

    def edit_code(
        self, parent: QWidget, name: str, description: str, color: str | None
    ) -> tuple[str, str, str | None] | None:
        dialog = CodeEditDialog(parent, name, description, color)
        return dialog.values() if dialog.exec() == QDialog.DialogCode.Accepted else None

    def choose_parent(self, parent: QWidget, labels: tuple[str, ...], current: int) -> int | None:
        label, ok = QInputDialog.getItem(
            parent, messages.MOVE_CODE.rstrip("\u2026"), messages.CHOOSE_PARENT, list(labels), current, False
        )
        return labels.index(label) if ok and label in labels else None

    def confirm_unsaved_memo(self, parent: QWidget) -> UnsavedMemoChoice:
        box = QMessageBox(parent)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(messages.MEMO_UNSAVED_TITLE)
        box.setText(messages.MEMO_UNSAVED_TEXT)
        save = box.addButton(messages.MEMO_UNSAVED_SAVE, QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton(messages.MEMO_UNSAVED_DISCARD, QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(messages.MEMO_UNSAVED_CANCEL, QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is save:
            return "save"
        if clicked is discard:
            return "discard"
        return "cancel"

    def confirm_memo_action(self, parent: QWidget, title: str, text: str, accept_label: str) -> bool:
        return self.confirm_group_action(parent, title, text, accept_label)

    def choose_memo_link(
        self, parent: QWidget, options: MemoLinkOptions, already_linked: frozenset[MemoTarget]
    ) -> MemoTarget | None:
        dialog = MemoLinkDialog(parent, options, already_linked)
        return dialog.selected_target() if dialog.exec() == QDialog.DialogCode.Accepted else None

    def show_target_memos(
        self,
        parent: QWidget,
        target_caption: str,
        linked_memos: tuple[MemoSummary, ...],
        all_memos: tuple[MemoSummary, ...],
    ) -> TargetMemoAction | None:
        dialog = TargetMemosDialog(parent, target_caption, linked_memos, all_memos)
        return dialog.chosen_action() if dialog.exec() == QDialog.DialogCode.Accepted else None

    def edit_quotation_comment(self, parent: QWidget, view: QuotationView) -> str | None:
        dialog = QuotationCommentDialog(parent, view)
        return dialog.comment_text() if dialog.exec() == QDialog.DialogCode.Accepted else None

    def configure_comparison(
        self,
        parent: QWidget,
        codes: tuple[CodeNode, ...],
        options: DocumentFilterOptions,
        current: ComparativeQuery | None,
        preselected_code_id: CodeId | None,
    ) -> ComparativeQuery | None:
        dialog = ComparisonDialog(
            parent,
            codes,
            options,
            current=current,
            preselected_code_id=preselected_code_id,
        )
        return dialog.selected_query() if dialog.exec() == QDialog.DialogCode.Accepted else None


#: The export-format selector of the save dialog: one filter per format (D3: Markdown, CSV, text, Excel).
EXPORT_FILTER_BY_FORMAT: Final = {
    ExportFormat.MARKDOWN: "Markdown (*.md)",
    ExportFormat.CSV: "CSV (*.csv)",
    ExportFormat.TEXT: "Texto (*.txt)",
    ExportFormat.XLSX: "Excel (*.xlsx)",
}
EXPORT_FILTERS: Final = ";;".join(EXPORT_FILTER_BY_FORMAT.values())
TABULAR_EXPORT_FILTER_BY_FORMAT: Final = {
    ExportFormat.XLSX: "Excel (*.xlsx)",
    ExportFormat.CSV: "CSV (*.csv)",
    ExportFormat.MARKDOWN: "Markdown (*.md)",
}
TABULAR_EXPORT_FILTERS: Final = ";;".join(TABULAR_EXPORT_FILTER_BY_FORMAT.values())
MEMO_EXPORT_FILTERS: Final = "Markdown (*.md)"
REFI_EXPORT_FILTERS: Final = "Paquete REFI-QDA (*.qdpx)"


def export_choice(
    path: str,
    selected_filter: str,
    *,
    allowed: dict[ExportFormat, str] = EXPORT_FILTER_BY_FORMAT,
    default_format: ExportFormat = ExportFormat.MARKDOWN,
) -> tuple[Path, ExportFormat]:
    """The export target and format from the save dialog: a known suffix typed by the user decides the format;
    otherwise the selected filter does, and its suffix is appended."""
    target = Path(path)
    for export_format in allowed:
        if target.suffix.lower() == f".{export_format.value}":
            return target, export_format
    chosen = next((f for f, label in allowed.items() if label == selected_filter), default_format)
    return target.with_name(f"{target.name}.{chosen.value}"), chosen


def single_format_export_path(path: str, suffix: str) -> Path:
    """Append ``suffix`` unless ``path`` already ends with it (case-insensitive)."""
    target = Path(path)
    if target.suffix.lower() == suffix.lower():
        return target
    return target.with_name(f"{target.name}{suffix}")


@dataclass(slots=True)
class Pending:
    """A submitted request waiting for its reply."""

    request: Request
    on_success: SuccessHandler
    on_error: Callable[[ErrorInfo], bool | None] | None
    generation: int
    state: RequestState = "queued"


@dataclass(frozen=True, slots=True)
class _RetrievalDisplay:
    """The read that produced the visible rows and counts, even during a refresh."""

    seq: int
    documents_in_scope: int | None = None  # only filtered retrievals report document scope


@dataclass(frozen=True, slots=True)
class _ContextWanted:
    """The one replaceable desired context request (Stage A9.3c2b2): the newest selection's quotation and full typed
    anchor, with the sequence number and project generation it was wanted under."""

    seq: int
    generation: int
    request: LoadQuotationContext


@dataclass(frozen=True, slots=True)
class _ContextShown:
    """The verified context on screen, with what it was shown under (it is what "Ir a la cita" revalidates)."""

    seq: int
    generation: int
    request: LoadQuotationContext
    context: QuotationContext


def _titled(title: str, hint: str) -> str:
    """A column title, followed by its empty-state hint when there is one."""
    return f"{title} {chr(0x2014)} {hint}" if hint else title


def _item(text: str, identifier: str) -> QListWidgetItem:
    item = QListWidgetItem(text)
    item.setData(ID_ROLE, identifier)
    return item


def _preview(view: QuotationView) -> str:
    return quotation_preview(view)


def _codes_text(view: QuotationView) -> str:
    """The quotation's codes in export order (code name, code id, coding id), or "Sin c\u00f3digo"."""
    if not view.codings:
        return messages.NO_CODES
    return f"{messages.CODES_LABEL}: " + "; ".join(c.code_name for c in view.codings)


def _quotation_label(view: QuotationView) -> str:
    base = f"{_preview(view)} \u2014 {_codes_text(view)}"
    return f"{base} \u00b7 {messages.QUOTATION_HAS_COMMENT}" if view.comment else base


class MainWindow(QMainWindow):
    def __init__(self, prompts: Prompts | None = None) -> None:
        super().__init__()
        self.setWindowTitle("AspicioQDA")
        window_icon = load_logo_icon()
        if not window_icon.isNull():
            self.setWindowIcon(window_icon)
        self.prompts: Prompts = prompts if prompts is not None else QtPrompts()
        self._pending: dict[int, Pending] = {}
        #: ``(request id, request type, state)`` transitions; content-free (for diagnostics and tests).
        self.request_log: list[tuple[int, str, RequestState]] = []
        self._generation = 0
        self._closing = False
        self._project_open = False
        #: Tier A1: one backup-restore flow at a time (listing -> selection -> confirmation -> restore).
        self._restore_flow_active = False
        self._backup_listing_seq = 0
        self._binding: DisplayedDocument | None = None
        self._document_request: int | None = None
        self._quotations: dict[str, QuotationView] = {}
        #: Issue #7: session-only pastel color per quotation id and the last assigned color (never repeated).
        self._quotation_colors: dict[str, str] = {}
        self._last_quotation_color: str | None = None
        self._popover_quotation_id: QuotationId | None = None
        self._selection_palette_backup: tuple[QColor, QColor] | None = None
        self._selection_palette_customized = False
        self._acting_author: AuthorId | None = None
        #: Session-only recency order for the Ctrl+K code picker (newest first; reset when a project closes).
        self._recent_code_ids: list[CodeId] = []
        #: The coded quotations listed for the selected code, by quotation id (Stage 5.7).
        self._coded: dict[str, QuotationView] = {}
        #: The codings that matched for each listed quotation (Stage 6b).
        self._coded_matches: dict[str, tuple[MatchedCoding, ...]] = {}
        #: The panel's retrieval sequence (Stage 6b.2): advanced by every request and every clearing of the panel.
        self._retrieval_seq = 0
        self._retrieval_pending_seq: int | None = None
        self._retrieval_display: _RetrievalDisplay | None = None
        #: The retrieval filter of the panel (Stage A9.2c1): session state only, independent of the navigator's filter.
        #: ``_retrieval_options_seq`` numbers the requests for the dialog's options (strict latest wins).
        self._retrieval_filter: RetrievalFilter = EMPTY_RETRIEVAL_FILTER
        self._retrieval_filter_state: RetrievalFilterState = "ready"
        self._retrieval_filter_invalid = False
        self._retrieval_options_seq = 0
        #: Stage A9.2c2. ``_retrieval_stale``: a metadata change happened and the criteria were not yet reconciled
        #: with options read after it. ``_retrieval_syncing``: the panel is held back (nothing is asked) until those
        #: options arrive. ``_retrieval_dialog_wanted`` keeps a requested dialog alive when a refresh overtakes its
        #: options request; ``_retrieval_dialog_open`` is true while the (modal) dialog is shown. ``_retrieval_names``
        #: remembers the names last seen for ids, only to word the notice of a removed reference.
        self._retrieval_stale = False
        self._retrieval_syncing = False
        self._retrieval_dialog_wanted = False
        self._retrieval_dialog_open = False
        self._retrieval_dialog_invoker: QWidget | None = None
        self._retrieval_options: RetrievalFilterOptions | None = None
        self._retrieval_names: dict[str, str] = {}
        #: Stage A9.2f. ``_retrieval_unfiltered_failed``: the unfiltered retrieval was refused (set after the panel is
        #: cleared, so the details can tell a failure from a load in progress; the filtered failure is its own state).
        #: ``_retrieval_details_showing`` is true while the details are open (they close when the retrieval changes).
        self._retrieval_unfiltered_failed = False
        self._retrieval_details_showing = False
        #: Stage A9.4. What the panel shows right now, as the result that produced it (``None`` while nothing valid is
        #: shown: loading, failed, cleared, no code). The export carries it; the worker refuses the export unless the
        #: project still gives exactly this retrieval.
        self._retrieval_shown: ShownRetrieval | None = None
        self._document_names: dict[str, str] = {}
        #: The document groups as last loaded (Stage A7.3) and the sequence of the groups panel: advanced by every
        #: load and every clearing, so a reply applies only if it answers the newest request (strict latest wins).
        self._groups: tuple[DocumentGroupView, ...] = ()
        self._groups_seq = 0
        #: The attribute definitions and the selected document's attributes as last loaded (Stage A7.4), each with
        #: its own request sequence: advanced by every load and every clearing, so a reply applies only if it answers
        #: the newest request of its panel (strict latest wins). The document panel's reply must also still be for
        #: the selected document.
        self._attributes: tuple[AttributeDefinition, ...] = ()
        self._attributes_seq = 0
        self._doc_attrs: DocumentAttributes | None = None
        self._doc_attrs_seq = 0
        #: The quotation the user last asked to navigate to: (document id, quotation id). Only the latest request
        #: counts; it is applied once that document is shown from its most recent load.
        self._target: tuple[DocumentId, QuotationId] | None = None
        #: The document filter (Stage A7.6), session state only: the criteria, their state, the document ids that
        #: passed (the last accepted answer), which ids the list may show (``None``: all) and the options last loaded
        #: (for labels). The filter options and the filtered results each have their own request sequence, advanced
        #: by every request and every clearing, so a reply applies only if it answers the newest request of its
        #: sequence (and, for results, the criteria that are active); ``_filter_dialog_wanted`` keeps a requested
        #: dialog alive when a refresh overtakes its options request; ``_filter_results_stale`` says that something
        #: the filter depends on changed and the results must be asked for again.
        self._filter: DocumentFilter = EMPTY_FILTER
        self._filter_state: FilterState = "none"
        self._filter_matches: frozenset[str] = frozenset()
        self._visible_ids: frozenset[str] | None = None
        self._filter_options: DocumentFilterOptions | None = None
        self._filter_options_seq = 0
        self._filter_results_seq = 0
        self._filter_dialog_wanted = False
        self._filter_dialog_invoker: QWidget | None = None
        self._filter_results_stale = False
        self._documents_known = False
        #: Stage A9.3c2b2, the quotation context preview (session state only, never stored). ``_context_seq`` is the
        #: strict latest-request-wins token: advanced by every new wish (also A -> B -> A) and every invalidation.
        #: ``_context_wanted`` is the single replaceable desired request. At most one ``LoadQuotationContext`` is
        #: outstanding at a time: it is the entry of ``_pending`` itself, so a reply that is discarded (another project
        #: generation, closing) frees the slot like any other. ``_context_shown`` is the verified context on screen;
        #: ``_context_origin`` the widget that opened the page (where the focus goes back to).
        self._context_seq = 0
        self._context_wanted: _ContextWanted | None = None
        self._context_shown: _ContextShown | None = None
        self._context_origin: QWidget | None = None
        #: Stage A9.3c2b3: the open "Ampliar contexto" window and the verified context it was opened with. Both are
        #: ``None`` unless its modal loop is running; any loss of that context dismisses it.
        self._context_dialog: ContextDialog | None = None
        self._context_dialog_shown: _ContextShown | None = None
        #: Stage A8.3: memos state and strict latest-request-wins sequences.
        self._memos: tuple[MemoSummary, ...] = ()
        self._memos_loaded_once = False
        self._memos_seq = 0
        self._memo_detail_seq = 0
        self._memo_evidence_seq = 0
        self._memo_link_options_seq = 0
        self._target_memos_seq = 0
        self._memo_evidence_dialog: ContextDialog | None = None
        #: Stage A10.3: full-corpus search & KWIC state and strict latest-request-wins sequences.
        self._search_seq = 0
        self._search_options_seq = 0
        self._search_criteria: RetrievalFilter = EMPTY_RETRIEVAL_FILTER
        self._search_results: SearchResults | None = None
        self._search_shown: ShownSearch | None = None
        self._search_loaded_hits: list[SearchHit] = []
        self._search_active_query: SearchQuery | None = None
        self._search_active_criteria: RetrievalFilter = EMPTY_RETRIEVAL_FILTER
        self._search_options: RetrievalFilterOptions | None = None
        self._search_scope_dialog_open = False
        self._search_scope_dialog_wanted = False
        self._search_highlight: tuple[DocumentId, CpRange] | None = None
        self._range_target: tuple[DocumentId, CpRange] | None = None
        #: Stage A11.3: comparative retrieval state and strict latest-request-wins sequences.
        self._comparison_seq = 0
        self._comparison_options_seq = 0
        self._comparison_context_seq = 0
        self._comparison_query: ComparativeQuery | None = None
        self._comparison_result: ComparativeRetrieval | None = None
        self._comparison_shown: ShownComparison | None = None
        self._comparison_options: DocumentFilterOptions | None = None
        self._comparison_dialog_open = False
        self._comparison_dialog_wanted = False
        self._comparison_preselect_code: CodeId | None = None
        self._comparison_context_dialog: ContextDialog | None = None
        #: Stage A12.3: modal read-only REFI-QDA export report dialog tracked for clean project-close dismissal.
        self._refi_report_dialog: RefiExportReportDialog | None = None
        #: Stage A14.2: modal read-only About / Third-Party Licenses dialog tracked for clean shutdown dismissal.
        self._licenses_dialog: LicensesDialog | None = None
        #: Stage A13.2: keep references to Qt 6.12 styleHints/accessibilityHints to prevent shiboken6 lifetime crash.
        self._style_hints: QStyleHints | None = None
        self._accessibility_hints: QAccessibilityHints | None = None
        self._last_center_tab_index: int = 0
        self.coding = CodingController(self)

        # Stage A9.3c3.2: both header labels are elided and never ask for a minimum width: a status text (the busy
        # indicator appears for a few milliseconds around every request) must not decide the window's minimum width.
        # Their whole text stays ``text()``, the tooltip and the accessible name.
        self.status_label = _StatusLabel("Sin proyecto abierto")
        self.status_label.setObjectName("projectStatus")
        self.busy_indicator = _StatusLabel("")
        self.busy_indicator.setObjectName("busyIndicator")
        self.author_combo = QComboBox()
        self.author_combo.setObjectName("actingAuthor")
        self.author_combo.setAccessibleName(messages.AUTHOR_ACCESSIBLE)
        self.author_combo.setToolTip(messages.AUTHOR_HINT)
        self.banner_icon = QLabel()
        self.banner_icon.setObjectName("messageBannerIcon")
        self.banner_icon.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.banner_icon.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.banner_icon.setVisible(False)
        self.banner = QLabel("")
        self.banner.setObjectName("messageBanner")
        self.banner.setAccessibleName(messages.BANNER_ACCESSIBLE)
        self.banner.setWordWrap(True)
        self.banner_kind = "none"
        self.documents = DocumentList()  # hidden rows can never be chosen with the keyboard (Stage A7.6)
        self.documents.setObjectName("documents")
        self.documents.setAccessibleName(messages.DOCUMENTS_ACCESSIBLE)
        self.documents.setMinimumHeight(36)  # Stage A13.1 (D6(B)): reclaim vertical headroom for QMenuBar & 200% DPI
        self.text_view = QuotationTextView()
        self.text_view.setObjectName("documentText")
        self.text_view.setAccessibleName(messages.DOCUMENT_TEXT_ACCESSIBLE)
        self.text_view.setAccessibleDescription(messages.DOCUMENT_TEXT_ACCESSIBLE_DESCRIPTION)
        self.text_view.setReadOnly(True)
        self.text_view.setTabChangesFocus(True)
        # Keep the viewport width constant across document switches (Stage 6a). With the default "as needed" policy
        # the bar appears only after a long document is laid out, which narrows the viewport, re-wraps the text and
        # clamps the scroll position that navigation had just computed, leaving a late target outside the view.
        self.text_view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.text_view.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.quotation_popover = QuotationCodesPopover(self.text_view.viewport())
        self.quotation_popover.hide()
        self.quotation_popover.add_code_requested.connect(self._add_code_to_active_quotation)
        self.quotation_popover.dismiss_requested.connect(self._dismiss_active_quotation)
        self.text_view.clicked.connect(self._handle_text_click)
        self.text_view.selection_started.connect(self._handle_selection_started)
        self.text_view.dismiss_requested.connect(self._dismiss_active_quotation)
        self.text_view.geometry_changed.connect(self._position_quotation_popover)
        self.document_quotations = QListWidget()
        self.document_quotations.setObjectName("documentQuotations")
        self.document_quotations.setAccessibleName(messages.DOCUMENT_QUOTATIONS_ACCESSIBLE)
        self.codes = CodeTree()  # Stage 5.8: the codebook hierarchy
        self.codes.setObjectName("codes")
        self.codes.setAccessibleName(messages.CODES_TREE_ACCESSIBLE)
        self.coded_quotations = QListWidget()
        self.coded_quotations.setObjectName("codedQuotations")
        self.coded_quotations.setAccessibleName(messages.RETRIEVAL_TAB_TITLE)
        self.coded_quotations.setWordWrap(True)  # Stage 6b: the match description must not be cut off
        self.include_subcodes = QCheckBox(messages.INCLUDE_SUBCODES)  # Stage 6b: unchecked by default, session only
        self.include_subcodes.setObjectName("includeSubcodes")
        self.coded_counts = _CountsLabel()  # whole text wrapped without a filter; one abridged line with one (A9.2e)
        self.groups = QListWidget()  # Stage A7.3: the document groups, with their member counts
        self.groups.setObjectName("groups")
        self.groups.setAccessibleName(messages.GROUPS_TITLE)
        self.groups.setMinimumHeight(36)
        self.groups.setWordWrap(True)  # a long name wraps, so the member count at its end is never cut off
        self.groups.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.groups.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.group_members = QListWidget()  # the members of the selected group
        self.group_members.setObjectName("groupMemberList")
        self.group_members.setAccessibleName(messages.GROUP_MEMBERS_TITLE)
        self.group_members.setMinimumHeight(36)
        self.group_hint = QLabel("")
        self.group_hint.setObjectName("groupHint")
        self.group_hint.setWordWrap(True)
        self.attributes = self._attribute_table(("Nombre", "Tipo", "Valores"), "attributes")
        self.attributes.setAccessibleName(messages.ATTRIBUTES_TITLE)
        self.doc_attribute_table = self._attribute_table(("Atributo", "Tipo", "Valor"), "documentAttributes")
        self.doc_attribute_table.setAccessibleName(messages.DOCUMENT_ATTRIBUTES_TITLE)
        self.attribute_hint = _FixedHintLabel("")
        self.attribute_hint.setObjectName("attributeHint")
        self.attribute_hint.setBuddy(self.attributes)
        self._fixed_hint(self.attribute_hint)
        self.doc_attribute_hint = _FixedHintLabel("")
        self.doc_attribute_hint.setObjectName("documentAttributeHint")
        self.doc_attribute_hint.setBuddy(self.doc_attribute_table)
        self._fixed_hint(self.doc_attribute_hint)

        self.right_panel = QWidget()
        self.right_panel.setObjectName("rightPanel")
        right_layout = QVBoxLayout(self.right_panel)
        for title, widget in (
            ("Citas del documento", self.document_quotations),
            ("C\u00f3digos", self.codes),
        ):
            pane_label = QLabel(title)
            pane_label.setBuddy(widget)
            right_layout.addWidget(pane_label)
            right_layout.addWidget(widget)

        self.retrieval_panel = QWidget()
        self.retrieval_panel.setObjectName("retrievalPanel")
        retrieval_layout = QVBoxLayout(self.retrieval_panel)
        retrieval_layout.addWidget(self._build_retrieval_heading(messages.RETRIEVAL_TAB_TITLE))
        retrieval_layout.addWidget(self.include_subcodes)
        retrieval_layout.addWidget(self.coded_counts)
        retrieval_layout.addWidget(self.coded_quotations)

        self.memos_panel = MemosPanel()
        self.memos_panel.new_memo_requested.connect(self.new_memo)
        self.memos_panel.save_memo_requested.connect(self.save_memo)
        self.memos_panel.reload_memo_requested.connect(self.reload_current_memo)
        self.memos_panel.delete_memo_requested.connect(self.delete_memo)
        self.memos_panel.link_memo_requested.connect(self.link_current_memo)
        self.memos_panel.open_evidence_requested.connect(self.open_selected_memo_evidence)
        self.memos_panel.unlink_evidence_requested.connect(self.unlink_selected_memo_evidence)
        self.memos_panel.export_memo_requested.connect(self.export_current_memo)
        self.memos_panel.export_all_memos_requested.connect(self.export_all_memos)
        self.memos_panel.memo_selection_requested.connect(self._memo_list_selection_requested)

        self.search_panel = SearchPanel()
        self.search_panel.search_requested.connect(self.run_search)
        self.search_panel.clear_requested.connect(self.clear_search)
        self.search_panel.scope_filter_requested.connect(self.open_search_scope_dialog)
        self.search_panel.scope_clear_requested.connect(self.clear_search_scope)
        self.search_panel.hit_activated.connect(self._navigate_to_search_hit)
        self.search_panel.load_more_requested.connect(self.load_more_search_results)
        self.search_panel.export_requested.connect(self.export_search_results)

        self.comparison_panel = ComparisonPanel()
        self.comparison_panel.configure_requested.connect(self.open_comparison_dialog)
        self.comparison_panel.clear_requested.connect(self.clear_comparison)
        self.comparison_panel.export_requested.connect(self.export_comparison)
        self.comparison_panel.quotation_activated.connect(self._navigate_from_comparison)
        self.comparison_panel.quotation_context_requested.connect(self._open_comparison_quotation_context)

        self.center_tabs = QTabWidget()
        self.center_tabs.setObjectName("centerTabs")
        self.center_tabs.setAccessibleName(messages.CENTER_TABS_ACCESSIBLE)
        self.center_tabs.setTabsClosable(False)
        self.center_tabs.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        tab_bar = self.center_tabs.tabBar()
        tab_bar.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        for btn_name, accessible in (
            ("ScrollLeftButton", messages.TAB_SCROLL_LEFT_ACCESSIBLE),
            ("ScrollRightButton", messages.TAB_SCROLL_RIGHT_ACCESSIBLE),
        ):
            scroll_btn = tab_bar.findChild(QToolButton, btn_name)
            if scroll_btn is not None:
                scroll_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                scroll_btn.setAccessibleName(accessible)
                scroll_btn.setToolTip(accessible)
        self.center_tabs.addTab(self.text_view, messages.DOCUMENT_TAB_TITLE)
        self.center_tabs.addTab(self.retrieval_panel, messages.RETRIEVAL_TAB_TITLE)
        self.center_tabs.addTab(self.memos_panel, messages.MEMOS_TAB_TITLE)
        self.center_tabs.addTab(self.search_panel, messages.SEARCH_TAB_TITLE)
        self.center_tabs.addTab(self.comparison_panel, messages.COMPARISON_TAB_TITLE)
        self._last_center_tab_index = self.center_tabs.currentIndex()
        self.center_tabs.currentChanged.connect(self._center_tab_changed)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(6, 4, 6, 4)  # Stage A13.1 (D6(B)): compact spacing to offset QMenuBar height
        left_layout.setSpacing(3)
        left_layout.addLayout(self._build_documents_heading())
        left_layout.addWidget(self.documents)
        groups_label = QLabel(messages.GROUPS_TITLE)
        groups_label.setBuddy(self.groups)
        left_layout.addWidget(groups_label)
        left_layout.addWidget(self.groups)
        members_label = QLabel(messages.GROUP_MEMBERS_TITLE)
        members_label.setBuddy(self.group_members)
        left_layout.addWidget(members_label)
        left_layout.addWidget(self.group_hint)
        left_layout.addWidget(self.group_members)
        splitter = QSplitter()
        splitter.addWidget(left)
        splitter.addWidget(self.center_tabs)
        splitter.addWidget(self.right_panel)
        splitter.setStretchFactor(1, 3)
        header = QHBoxLayout()
        header.addWidget(self.status_label, 1)
        author_label = QLabel("Autor\u00eda activa:")
        author_label.setBuddy(self.author_combo)
        header.addWidget(author_label)
        header.addWidget(self.author_combo)
        header.addWidget(self.busy_indicator)
        banner_row = QHBoxLayout()
        banner_row.setContentsMargins(0, 0, 0, 0)
        banner_row.setSpacing(4)
        banner_row.addWidget(self.banner_icon, 0, Qt.AlignmentFlag.AlignTop)
        banner_row.addWidget(self.banner, 1)
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addLayout(header)
        layout.addLayout(banner_row)
        rows = QSplitter(Qt.Orientation.Vertical)  # the attribute panels under the document panes (Stage A7.4)
        rows.addWidget(splitter)
        rows.addWidget(self._build_bottom_stack())
        rows.setChildrenCollapsible(False)
        rows.setStretchFactor(0, 1)
        rows.setStretchFactor(1, 0)
        rows.setSizes([10000, 150])  # Stage A13.1: offset native QMenuBar height to preserve document reading height
        layout.addWidget(rows)
        self.setCentralWidget(central)
        # The preview's own tab order (text, "Ir a la cita", "Volver a atributos") is set inside the widget before it
        # joins the window, and joining puts its buttons ahead of its text. Restore it here (Stage A9.3c2b2), and keep
        # the centre tabs and retrieval controls in a deterministic keyboard chain (Stage A9.6): Shift+Tab from the
        # preview's text goes straight back to the coded quotations.
        preview = self.context_preview
        QWidget.setTabOrder(self.group_members, self.document_quotations)
        QWidget.setTabOrder(self.document_quotations, self.codes)
        QWidget.setTabOrder(self.codes, self.center_tabs.tabBar())
        QWidget.setTabOrder(self.center_tabs.tabBar(), self.text_view)
        QWidget.setTabOrder(self.text_view, self.retrieval_filter_button)
        QWidget.setTabOrder(self.retrieval_filter_button, self.include_subcodes)
        QWidget.setTabOrder(self.include_subcodes, self.coded_quotations)
        QWidget.setTabOrder(self.coded_quotations, preview.body)
        QWidget.setTabOrder(preview.body, preview.go_button)
        QWidget.setTabOrder(preview.go_button, preview.back_button)
        QWidget.setTabOrder(preview.back_button, preview.expand_button)
        QWidget.setTabOrder(self.memos_panel.new_button, self.memos_panel.export_button)
        QWidget.setTabOrder(self.memos_panel.export_button, self.memos_panel.memo_list)
        QWidget.setTabOrder(self.memos_panel.memo_list, self.memos_panel.title_edit)
        QWidget.setTabOrder(self.memos_panel.title_edit, self.memos_panel.body_edit)
        QWidget.setTabOrder(self.memos_panel.body_edit, self.memos_panel.save_button)
        QWidget.setTabOrder(self.memos_panel.save_button, self.memos_panel.reload_button)
        QWidget.setTabOrder(self.memos_panel.reload_button, self.memos_panel.link_button)
        QWidget.setTabOrder(self.memos_panel.link_button, self.memos_panel.delete_button)
        QWidget.setTabOrder(self.memos_panel.delete_button, self.memos_panel.evidence_list)
        QWidget.setTabOrder(self.memos_panel.evidence_list, self.memos_panel.open_evidence_button)
        QWidget.setTabOrder(self.memos_panel.open_evidence_button, self.memos_panel.unlink_button)
        QWidget.setTabOrder(self.search_panel.query_edit, self.search_panel.search_button)
        QWidget.setTabOrder(self.search_panel.search_button, self.search_panel.clear_button)
        QWidget.setTabOrder(self.search_panel.clear_button, self.search_panel.scope_button)
        QWidget.setTabOrder(self.search_panel.scope_button, self.search_panel.ignore_diacritics_check)
        QWidget.setTabOrder(self.search_panel.ignore_diacritics_check, self.search_panel.case_sensitive_check)
        QWidget.setTabOrder(self.search_panel.case_sensitive_check, self.search_panel.whole_word_check)
        QWidget.setTabOrder(self.search_panel.whole_word_check, self.search_panel.results_table)
        QWidget.setTabOrder(self.search_panel.results_table, self.search_panel.go_to_button)
        QWidget.setTabOrder(self.search_panel.go_to_button, self.search_panel.load_more_button)
        QWidget.setTabOrder(self.search_panel.load_more_button, self.search_panel.export_button)
        QWidget.setTabOrder(self.comparison_panel.configure_button, self.comparison_panel.clear_button)
        QWidget.setTabOrder(self.comparison_panel.clear_button, self.comparison_panel.export_button)
        QWidget.setTabOrder(self.comparison_panel.export_button, self.comparison_panel.layout_toggle_button)

        toolbar = self.addToolBar("Proyecto")
        self.action_new = self._action(toolbar, "Nuevo proyecto\u2026", self.new_project)
        self.action_open = self._action(toolbar, "Abrir proyecto\u2026", self.open_project)
        self.action_close = self._action(toolbar, "Cerrar proyecto", self.close_project)
        self.action_import = self._action(toolbar, "Importar documento\u2026", self.import_document)
        self.action_quote = self._action(toolbar, "Crear cita", self.create_quotation)
        self.action_new_code = self._action(toolbar, "Nuevo c\u00f3digo\u2026", self.new_code)
        self.action_apply = self._action(toolbar, "Aplicar c\u00f3digo", self.apply_code)
        self.action_quote_code = self._action(
            toolbar, "Crear cita y aplicar c\u00f3digo", self.create_quotation_and_code
        )
        self.action_remove_coding = self._action(toolbar, f"{messages.REMOVE_CODING}\u2026", self.remove_coding)
        self.action_go_to = self._action(toolbar, messages.GO_TO_QUOTATION, self.go_to_coded_quotation)
        self.action_add_author = self._action(toolbar, "A\u00f1adir autor\u00eda\u2026", self.add_author)
        self.action_export = self._action(toolbar, "Exportar resultados\u2026", self.export_results)
        codebook = self.addToolBar("C\u00f3digos")
        self.action_new_subcode = self._action(codebook, messages.NEW_SUBCODE, self.new_subcode)
        self.action_edit_code = self._action(codebook, messages.EDIT_CODE, self.edit_code)
        self.action_move_code = self._action(codebook, messages.MOVE_CODE, self.move_code)
        self.action_export_codebook = self._action(codebook, messages.EXPORT_CODEBOOK, self.export_codebook)
        self.action_show_retrieval_tab = self._plain_action(
            messages.SHOW_RETRIEVAL_TAB, lambda: self.show_retrieval_tab(focus_list=True)
        )
        self.codes.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)  # also from the keyboard menu key
        for action in (
            self.action_new_code,
            self.action_new_subcode,
            self.action_edit_code,
            self.action_move_code,
            self.action_apply,
            self.action_show_retrieval_tab,
        ):
            self.codes.addAction(action)

        self.addToolBarBreak()  # its own row: every group action stays visible instead of sitting in an overflow menu
        groups_bar = self.addToolBar("Grupos")
        self.action_new_group = self._action(groups_bar, messages.NEW_GROUP, self.new_group)
        self.action_edit_group = self._action(groups_bar, messages.EDIT_GROUP, self.edit_group)
        self.action_group_members = self._action(groups_bar, messages.GROUP_MEMBERS, self.edit_group_members)
        self.action_delete_group = self._action(groups_bar, messages.DELETE_GROUP, self.delete_group)
        self.action_open_group_document = self._action(
            groups_bar, messages.OPEN_GROUP_DOCUMENT, self.open_group_document
        )
        self.groups.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        for action in (
            self.action_new_group,
            self.action_edit_group,
            self.action_group_members,
            self.action_delete_group,
        ):
            self.groups.addAction(action)

        # Stage A8.3: Memos toolbar on the same second toolbar row (no extra toolbar break, zero added height)
        memos_bar = self.addToolBar(messages.MEMOS_TAB_TITLE)
        self._memos_bar = memos_bar
        self.action_show_memos = self._plain_action(
            messages.SHOW_MEMOS_MENU_ITEM, lambda: self.show_memos_tab(focus_widget=True)
        )
        self.action_show_memos.setShortcut(QKeySequence("Ctrl+M"))
        self.action_show_memos.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.action_show_memos.setToolTip(messages.SHOW_MEMOS_TIP)
        self.addAction(self.action_show_memos)
        self.action_new_memo = self._plain_action(messages.MEMO_NEW, self.new_memo)
        self.action_delete_memo = self._plain_action(messages.MEMO_DELETE, self.delete_memo)
        self.action_document_memos = self._plain_action(messages.DOCUMENT_MEMOS, self.open_document_memos)
        self.action_code_memos = self._plain_action(messages.CODE_MEMOS, self.open_code_memos)
        self.action_quotation_memos = self._plain_action(messages.QUOTATION_MEMOS, self.open_quotation_memos)
        self.action_quotation_comment = self._plain_action(messages.QUOTATION_COMMENT, self.edit_quotation_comment)
        self.action_export_memo = self._plain_action(messages.MEMO_EXPORT_CURRENT, self.export_current_memo)
        self.action_export_all_memos = self._plain_action(messages.MEMO_EXPORT_ALL, self.export_all_memos)

        self.memos_menu = QMenu(messages.MEMOS_TAB_TITLE, self)
        self.memos_menu.setObjectName("memosMenu")
        self.memos_menu.addAction(self.action_show_memos)
        self.memos_menu.addAction(self.action_new_memo)
        self.memos_menu.addAction(self.action_delete_memo)
        self.memos_menu.addSeparator()
        self.memos_menu.addAction(self.action_document_memos)
        self.memos_menu.addAction(self.action_code_memos)
        self.memos_menu.addAction(self.action_quotation_memos)
        self.memos_menu.addSeparator()
        self.memos_menu.addAction(self.action_quotation_comment)
        self.memos_menu.addSeparator()
        self.memos_menu.addAction(self.action_export_memo)
        self.memos_menu.addAction(self.action_export_all_memos)

        self.memos_menu_button = QToolButton()
        self.memos_menu_button.setObjectName("memosMenuButton")
        self.memos_menu_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.memos_menu_button.setText(messages.SHOW_MEMOS_TAB)
        self.memos_menu_button.setAccessibleName(messages.MEMOS_TAB_TITLE)
        self.memos_menu_button.setToolTip(messages.SHOW_MEMOS_TIP)
        self.memos_menu_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.memos_menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.memos_menu_button.setAutoRaise(True)
        self.memos_menu_button.setMenu(self.memos_menu)
        memos_bar.addWidget(self.memos_menu_button)
        memos_bar.addAction(self.action_quotation_comment)

        # Stage A10.3: Search menu button on the same second toolbar row (no extra toolbar break, zero added height)
        self.action_show_search = self._plain_action(
            messages.SEARCH_MENU_ITEM, lambda: self.show_search_tab(focus_query=True)
        )
        self.action_show_search.setShortcuts([QKeySequence("Ctrl+Shift+F"), QKeySequence("Ctrl+F")])
        self.action_show_search.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.action_show_search.setToolTip(messages.SEARCH_TIP)
        self.addAction(self.action_show_search)

        self.action_export_search = self._plain_action(messages.SEARCH_EXPORT_MENU_ITEM, self.export_search_results)

        self.search_menu = QMenu(messages.SEARCH_TAB_TITLE, self)
        self.search_menu.setObjectName("searchMenu")
        self.search_menu.addAction(self.action_show_search)
        self.search_menu.addSeparator()
        self.search_menu.addAction(self.search_panel.action_scope_filter)
        self.search_menu.addAction(self.search_panel.action_scope_clear)
        self.search_menu.addSeparator()
        self.search_menu.addAction(self.action_export_search)

        self.search_menu_button = QToolButton()
        self.search_menu_button.setObjectName("searchMenuButton")
        self.search_menu_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.search_menu_button.setText(messages.SEARCH_TAB_TITLE)
        self.search_menu_button.setAccessibleName(messages.SEARCH_TAB_TITLE)
        self.search_menu_button.setToolTip(messages.SEARCH_TIP)
        self.search_menu_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.search_menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.search_menu_button.setAutoRaise(True)
        self.search_menu_button.setMenu(self.search_menu)
        memos_bar.addWidget(self.search_menu_button)

        # Stage A11.3: Comparative retrieval menu button on the same second toolbar row (no extra toolbar break)
        self.action_show_comparison = self._plain_action(
            messages.COMPARISON_MENU_SHOW, lambda: self.show_comparison_tab(focus_widget=True)
        )
        self.action_show_comparison.setShortcut(QKeySequence("Ctrl+Shift+R"))
        self.action_show_comparison.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.action_show_comparison.setToolTip(messages.COMPARISON_TIP)
        self.addAction(self.action_show_comparison)
        self.action_configure_comparison = self._plain_action(
            messages.COMPARISON_MENU_CONFIGURE, self.open_comparison_dialog
        )
        self.action_clear_comparison = self._plain_action(messages.COMPARISON_CLEAR, self.clear_comparison)
        self.action_export_comparison = self._plain_action(messages.COMPARISON_EXPORT_MENU_ITEM, self.export_comparison)
        self.action_compare_code = self._plain_action(messages.COMPARISON_CODE_ACTION, self.compare_selected_code)

        self.comparison_menu = QMenu(messages.COMPARISON_TAB_TITLE, self)
        self.comparison_menu.setObjectName("comparisonMenu")
        self.comparison_menu.addAction(self.action_show_comparison)
        self.comparison_menu.addAction(self.action_configure_comparison)
        self.comparison_menu.addAction(self.action_clear_comparison)
        self.comparison_menu.addSeparator()
        self.comparison_menu.addAction(self.action_export_comparison)

        self.comparison_menu_button = QToolButton()
        self.comparison_menu_button.setObjectName("comparisonMenuButton")
        self.comparison_menu_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.comparison_menu_button.setText(messages.COMPARISON_BUTTON)
        self.comparison_menu_button.setAccessibleName(messages.COMPARISON_TAB_TITLE)
        self.comparison_menu_button.setToolTip(messages.COMPARISON_TIP)
        self.comparison_menu_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.comparison_menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.comparison_menu_button.setAutoRaise(True)
        self.comparison_menu_button.setMenu(self.comparison_menu)
        memos_bar.addWidget(self.comparison_menu_button)

        # Stage A12.3: compact Export menu button on memos_bar (no extra QToolBar or toolbar break; never hosts
        # action_export_retrieval, which stays exclusively in retrieval_filter_button.menu() and coded_quotations).
        self.action_export_refi_qda = self._plain_action(messages.EXPORT_REFI_QDA, self.export_refi_qda)
        self.export_menu = QMenu(messages.EXPORT_MENU_BUTTON, self)
        self.export_menu.setObjectName("exportMenu")
        self.export_menu.addAction(self.action_export_refi_qda)
        self.export_menu.addSeparator()
        self.export_menu.addAction(self.action_export)
        self.export_menu.addAction(self.action_export_codebook)
        self.export_menu.addAction(self.action_export_all_memos)

        self.export_menu_button = QToolButton()
        self.export_menu_button.setObjectName("exportMenuButton")
        self.export_menu_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.export_menu_button.setText(messages.EXPORT_MENU_BUTTON)
        self.export_menu_button.setAccessibleName(messages.EXPORT_MENU_ACCESSIBLE)
        self.export_menu_button.setToolTip(messages.EXPORT_MENU_TIP)
        self.export_menu_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.export_menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.export_menu_button.setAutoRaise(True)
        self.export_menu_button.setMenu(self.export_menu)
        memos_bar.addWidget(self.export_menu_button)
        self._sync_memos_bar_button_heights()

        self.codes.addAction(self.action_compare_code)
        self.codes.addAction(self.action_code_memos)
        self.document_quotations.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        self.document_quotations.addAction(self.action_remove_coding)
        self.document_quotations.addAction(self.action_quotation_comment)
        self.document_quotations.addAction(self.action_quotation_memos)

        for bar in (toolbar, codebook, groups_bar, memos_bar):
            self._label_toolbar_overflow(bar)
        self.action_licenses = self._plain_action(messages.ACTION_LICENSES, self.open_licenses_dialog)
        self.action_restore_backup = self._plain_action(messages.ACTION_RESTORE_BACKUP, self.restore_backup)
        self.action_delete_code = self._plain_action(messages.DELETE_CODE, self.delete_code)
        self.action_delete_quotation = self._plain_action(messages.DELETE_QUOTATION, self.delete_quotation)
        self.action_delete_document = self._plain_action(messages.DELETE_DOCUMENT, self.delete_document)
        self.codes.addAction(self.action_delete_code)
        self.document_quotations.addAction(self.action_delete_quotation)
        self.quotation_popover_menu = QMenu(self.quotation_popover)
        self.quotation_popover_menu.addAction(self.action_remove_coding)
        self.quotation_popover_menu.addAction(self.action_quotation_comment)
        self.quotation_popover_menu.addAction(self.action_quotation_memos)
        self.quotation_popover.menu_button.setMenu(self.quotation_popover_menu)
        self.action_quote.setToolTip(messages.CREATE_QUOTATION_SHORTCUT_TIP)
        self._shortcut_create_quotation = QShortcut(QKeySequence("Ctrl+Q"), self.text_view)
        self._shortcut_create_quotation.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._shortcut_create_quotation.activated.connect(self.create_quotation)
        self._shortcut_code_picker = QShortcut(QKeySequence("Ctrl+K"), self.text_view)
        self._shortcut_code_picker.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._shortcut_code_picker.activated.connect(self.code_selected_passage)
        self._build_menu_bar()
        with contextlib.suppress(RuntimeError, AttributeError):
            hints = QGuiApplication.styleHints()
            if hints is not None:
                acc = hints.accessibility()
                if acc is not None:
                    self._style_hints = hints
                    self._accessibility_hints = acc
                    acc.contrastPreferenceChanged.connect(self._on_contrast_preference_changed)

        self.documents.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)  # also the keyboard menu key
        self.documents.addAction(self.action_filter_documents)
        self.documents.addAction(self.action_clear_filter)
        self.documents.addAction(self.action_delete_document)
        self.coded_quotations.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)  # also the menu key
        # Stage A9.3c2b2: the context preview. Alt+Enter belongs to this list alone (a widget shortcut: it is not
        # active anywhere else); Enter and double-click keep going to the passage (``itemActivated``).
        self.action_view_context = self._plain_action(messages.VIEW_QUOTATION_CONTEXT, self.view_quotation_context)
        self.action_view_context.setShortcuts([QKeySequence("Alt+Return"), QKeySequence("Alt+Enter")])
        self.action_view_context.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        self.coded_quotations.addAction(self.action_view_context)
        self.coded_quotations.addAction(self.action_delete_quotation)
        self.coded_quotations.addAction(self.action_filter_retrieval)
        self.coded_quotations.addAction(self.action_clear_retrieval_filter)
        self.coded_quotations.addAction(self.action_retrieval_details)
        self.coded_quotations.addAction(self.action_export_retrieval)

        self.documents.installEventFilter(self)  # Stage A9.3c3.2: see ``eventFilter``
        self.text_view.installEventFilter(self)  # Stage A13.2: re-render highlights after child palette updates
        self.documents.currentItemChanged.connect(self._document_selected)
        self.attributes.currentCellChanged.connect(lambda *_args: self._update_actions())
        self.groups.currentItemChanged.connect(self._group_selected)
        self.group_members.currentItemChanged.connect(lambda *_args: self._update_actions())
        self.group_members.itemActivated.connect(lambda _item: self.open_group_document())  # double-click or Enter
        self.document_quotations.currentItemChanged.connect(self._quotation_selected)
        self.codes.currentItemChanged.connect(self._code_selected)
        self.codes.itemActivated.connect(lambda _item, _col: self.show_retrieval_tab(focus_list=True))
        self.coded_quotations.currentItemChanged.connect(lambda *_args: self._update_actions())
        self.coded_quotations.currentItemChanged.connect(lambda *_args: self._refresh_context())
        self.coded_quotations.itemActivated.connect(self._coded_activated)  # double-click or Enter
        self.include_subcodes.toggled.connect(self._include_subcodes_toggled)
        self.author_combo.currentIndexChanged.connect(self._author_chosen)

        self.worker = SessionWorker()
        self.worker.request_started.connect(self._on_started)
        self.worker.replied.connect(self._on_reply)
        self.worker.start()
        self._refresh()

    # --- request lifecycle -----------------------------------------------------------------------------------------

    @staticmethod
    def _label_toolbar_overflow(toolbar: QToolBar) -> None:
        """Assign a Spanish accessible name and tooltip to a toolbar's overflow button (Stage A13.1)."""
        ext = toolbar.findChild(QToolButton, "qt_toolbar_ext_button")
        if ext is not None:
            name = messages.toolbar_overflow_accessible(toolbar.windowTitle())
            ext.setAccessibleName(name)
            ext.setToolTip(name)

    def _build_menu_bar(self) -> None:
        """Populate the native ``QMenuBar`` with compact Spanish menus reusing existing ``QAction``s (Stage A13.1).

        Provides Alt-mnemonic / F10 keyboard access to all 22 ``NoFocus`` toolbar actions plus panel and export
        commands with zero new global shortcuts (D3(A)), keeping ``action_export_retrieval`` and
        ``action_view_context`` exclusively in their existing menus.
        """
        menu_bar = self.menuBar()
        menu_bar.setObjectName("mainMenuBar")
        menu_bar.setAccessibleName(messages.MENU_BAR_ACCESSIBLE)

        self.menu_file = menu_bar.addMenu(messages.MENU_FILE)
        self.menu_file.setObjectName("menuFile")
        self.menu_file.addAction(self.action_new)
        self.menu_file.addAction(self.action_open)
        self.menu_file.addAction(self.action_close)
        self.menu_file.addAction(self.action_restore_backup)
        self.menu_file.addSeparator()
        self.menu_file.addAction(self.action_import)
        self.menu_file.addAction(self.action_add_author)
        self.menu_file.addAction(self.action_delete_document)
        self.menu_file.addSeparator()
        self.menu_file.addAction(self.action_filter_documents)
        self.menu_file.addAction(self.action_clear_filter)
        self.menu_file.addSeparator()
        self.menu_about = self.menu_file.addMenu(messages.MENU_ABOUT)
        self.menu_about.setObjectName("menuAbout")
        self.menu_about.addAction(self.action_licenses)

        self.menu_quotations = menu_bar.addMenu(messages.MENU_QUOTATIONS)
        self.menu_quotations.setObjectName("menuQuotations")
        self.menu_quotations.addAction(self.action_quote)
        self.menu_quotations.addAction(self.action_quote_code)
        self.menu_quotations.addAction(self.action_apply)
        self.menu_quotations.addAction(self.action_remove_coding)
        self.menu_quotations.addSeparator()
        self.menu_quotations.addAction(self.action_quotation_comment)
        self.menu_quotations.addAction(self.action_quotation_memos)
        self.menu_quotations.addAction(self.action_delete_quotation)
        self.menu_quotations.addSeparator()
        self.menu_quotations.addAction(self.action_go_to)

        self.menu_codes = menu_bar.addMenu(messages.MENU_CODES)
        self.menu_codes.setObjectName("menuCodes")
        self.menu_codes.addAction(self.action_new_code)
        self.menu_codes.addAction(self.action_new_subcode)
        self.menu_codes.addAction(self.action_edit_code)
        self.menu_codes.addAction(self.action_move_code)
        self.menu_codes.addAction(self.action_delete_code)
        self.menu_codes.addSeparator()
        self.menu_codes.addAction(self.action_show_retrieval_tab)
        self.menu_codes.addAction(self.action_compare_code)
        self.menu_codes.addAction(self.action_code_memos)

        self.menu_organize = menu_bar.addMenu(messages.MENU_ORGANIZE)
        self.menu_organize.setObjectName("menuOrganize")
        self.menu_organize.addAction(self.action_new_group)
        self.menu_organize.addAction(self.action_edit_group)
        self.menu_organize.addAction(self.action_group_members)
        self.menu_organize.addAction(self.action_delete_group)
        self.menu_organize.addAction(self.action_open_group_document)
        self.menu_organize.addSeparator()
        self.menu_organize.addAction(self.action_new_attribute)
        self.menu_organize.addAction(self.action_edit_attribute)
        self.menu_organize.addAction(self.action_delete_attribute)
        self.menu_organize.addAction(self.action_edit_document_attributes)

        self.menu_analysis = menu_bar.addMenu(messages.MENU_ANALYSIS)
        self.menu_analysis.setObjectName("menuAnalysis")
        self.menu_analysis.addAction(self.action_show_memos)
        self.menu_analysis.addAction(self.action_new_memo)
        self.menu_analysis.addAction(self.action_delete_memo)
        self.menu_analysis.addAction(self.action_document_memos)
        self.menu_analysis.addSeparator()
        self.menu_analysis.addAction(self.action_show_search)
        self.menu_analysis.addAction(self.search_panel.action_scope_filter)
        self.menu_analysis.addAction(self.search_panel.action_scope_clear)
        self.menu_analysis.addSeparator()
        self.menu_analysis.addAction(self.action_show_comparison)
        self.menu_analysis.addAction(self.action_configure_comparison)
        self.menu_analysis.addAction(self.action_clear_comparison)
        self.menu_analysis.addSeparator()
        self.menu_analysis.addAction(self.action_filter_retrieval)
        self.menu_analysis.addAction(self.action_clear_retrieval_filter)
        self.menu_analysis.addAction(self.action_retrieval_details)

        self.menu_export = menu_bar.addMenu(messages.MENU_EXPORT)
        self.menu_export.setObjectName("menuExport")
        self.menu_export.addAction(self.action_export_refi_qda)
        self.menu_export.addSeparator()
        self.menu_export.addAction(self.action_export)
        self.menu_export.addAction(self.action_export_codebook)
        self.menu_export.addSeparator()
        self.menu_export.addAction(self.action_export_memo)
        self.menu_export.addAction(self.action_export_all_memos)
        self.menu_export.addAction(self.action_export_search)
        self.menu_export.addAction(self.action_export_comparison)

    def _action(self, toolbar: object, label: str, slot: Callable[[], None]) -> QAction:
        action = QAction(label, self)
        action.triggered.connect(slot)
        toolbar.addAction(action)  # type: ignore[attr-defined]
        return action

    @property
    def idle(self) -> bool:
        """No request is waiting for its reply (used by tests)."""
        return not self._pending

    @property
    def change_pending(self) -> bool:
        return any(isinstance(p.request, CHANGES) for p in self._pending.values())

    #: The requests whose reply replaces what the retrieval panel shows (Stage A9.4): while one is on its way, the
    #: displayed result is not exportable, even though its rows may still be on screen.
    _RETRIEVAL_READS: Final = (LoadCodes, LoadCodeRetrieval, LoadFilteredCodeRetrieval)

    def _exportable_retrieval(self) -> ShownRetrieval | None:
        """The retrieval the panel shows, if and only if it may be exported right now (Stage A9.4): it was applied from
        a reply, nothing that replaces it is on its way (a code-tree load, a retrieval request, a change, a filter
        reconciliation), the window is open and not closing, and the selected code, the subcode toggle and the criteria
        are still the ones it answers. The very same object is compared again after the destination dialog."""
        shown = self._retrieval_shown
        if shown is None or not self._project_open or self._closing or self.change_pending:
            return None
        if any(isinstance(p.request, self._RETRIEVAL_READS) for p in self._pending.values()):
            return None
        if self._retrieval_stale or self._retrieval_syncing:
            return None
        if not shown.criteria.is_empty and self._retrieval_filter_state != "ready":
            return None
        if (
            self.codes.current_code_id() != shown.code_id
            or self.include_subcodes.isChecked() != shown.include_subcodes
            or self._retrieval_filter != shown.criteria
        ):
            return None
        return shown

    def _exportable_search(self) -> ShownSearch | None:
        """The displayed KWIC search results, if and only if they may be exported right now (Stage A12.3)."""
        shown = self._search_shown
        if shown is None or not self._project_open or self._closing or self.change_pending:
            return None
        if any(isinstance(p.request, LoadSearchResults) for p in self._pending.values()):
            return None
        if self._search_active_query != shown.query or self._search_criteria != shown.criteria:
            return None
        return shown

    def _exportable_comparison(self) -> ShownComparison | None:
        """The displayed comparative retrieval, if and only if it may be exported right now (Stage A12.3)."""
        shown = self._comparison_shown
        if shown is None or not self._project_open or self._closing or self.change_pending:
            return None
        if any(isinstance(p.request, (LoadComparativeRetrieval, LoadCodes)) for p in self._pending.values()):
            return None
        if self._comparison_query != shown.query or self._comparison_result is not shown.result:
            return None
        return shown

    def _log(self, request_id: int, state: RequestState) -> None:
        pending = self._pending.get(request_id)
        if pending is not None:
            pending.state = state
            self.request_log.append((request_id, type(pending.request).__name__, state))

    def _submit(
        self,
        request: Request,
        on_success: SuccessHandler,
        on_error: Callable[[ErrorInfo], bool | None] | None = None,
    ) -> int | None:
        """Queue ``request`` for the worker; ``None`` once the window is closing (nothing new is accepted)."""
        if self._closing:
            return None
        if isinstance(request, LIFECYCLE):
            self._generation += 1  # replies to anything submitted before belong to the previous project
        request_id = self.worker.submit(request)
        self._pending[request_id] = Pending(request, on_success, on_error, self._generation)
        self._log(request_id, "queued")
        self._refresh()
        return request_id

    def _may_start_change(self) -> bool:
        """Whether a user action may submit a change now (one change at a time; none while closing)."""
        if self._closing or self._restore_flow_active:
            return False
        if self.change_pending:
            self._show("info", messages.OPERATION_IN_PROGRESS)
            return False
        return True

    def _on_started(self, request_id: int) -> None:
        if request_id in self._pending:
            self._log(request_id, "running")
            self._refresh()

    def _on_reply(self, reply: object) -> None:
        assert isinstance(reply, Reply)
        pending = self._pending.get(reply.request_id)
        if pending is None:
            return  # unknown, or already settled while closing
        self._log(reply.request_id, "completed" if reply.error is None else "failed")
        del self._pending[reply.request_id]
        stale = self._closing or (pending.generation != self._generation and not isinstance(pending.request, LIFECYCLE))
        applied: bool | None = False
        if not stale:
            if reply.error is None:
                applied = pending.on_success(reply.value)
            elif pending.on_error is not None:
                applied = pending.on_error(reply.error) is not False  # a handler may report an obsolete error
            else:
                self._show_error(reply.error)
                applied = True
        if applied is False:
            self.request_log.append((reply.request_id, type(pending.request).__name__, "discarded"))
        self._pump_context()  # the reply (applied or not) has left ``_pending``: the one wanted context may go now
        self._refresh()

    def _refresh(self) -> None:
        if self._closing:
            self.busy_indicator.setText(messages.BUSY["CloseProject"])
        else:
            labels = {
                state: [
                    messages.BUSY.get(type(p.request).__name__, messages.LOADING)
                    for p in self._pending.values()
                    if p.state == state
                ]
                for state in ("running", "queued")
            }
            running, queued = labels["running"], labels["queued"]
            self.busy_indicator.setText(
                messages.busy_text(running[0] if running else None, queued[0] if queued else None, len(queued))
            )
        self._update_actions()

    def _update_actions(self) -> None:
        self._guard_context_dialog()
        self._sync_expand_control()
        is_open = self._project_open
        free = not self._closing and not self.change_pending and not self._restore_flow_active
        self.action_new.setEnabled(free and not is_open)
        self.action_open.setEnabled(free and not is_open)
        for action in (
            self.action_close,
            self.action_restore_backup,
            self.action_import,
            self.action_new_code,
            self.action_apply,
            self.action_add_author,
            self.action_export,
            self.action_export_codebook,
        ):
            action.setEnabled(free and is_open)
        selected = self._quotations.get(self._selected_id(self.document_quotations) or "")
        self.action_remove_coding.setEnabled(free and is_open and selected is not None and bool(selected.codings))
        self.action_delete_document.setEnabled(free and is_open and self._selected_document_id() is not None)
        active_quotation_for_delete = self._active_quotation_view()
        self.action_delete_quotation.setEnabled(free and is_open and active_quotation_for_delete is not None)
        node_for_delete = self.codes.current_node()
        self.action_delete_code.setEnabled(free and is_open and node_for_delete is not None)
        self.action_go_to.setEnabled(
            not self._closing and is_open and self._selected_id(self.coded_quotations) is not None
        )  # a read: allowed while a change is pending
        self.action_view_context.setEnabled(self._context_target() is not None)  # a read, like "Ir a la cita"
        attribute = self._selected_attribute()
        self.action_new_attribute.setEnabled(free and is_open)
        for action in (self.action_edit_attribute, self.action_delete_attribute):
            action.setEnabled(free and is_open and attribute is not None)
        shown = self._doc_attrs
        self.action_edit_document_attributes.setEnabled(
            free
            and is_open
            and shown is not None
            and bool(shown.rows)
            and shown.document_id == self._selected_document_id()
        )
        group = self._selected_group()
        self.action_new_group.setEnabled(free and is_open)
        for action in (self.action_edit_group, self.action_group_members, self.action_delete_group):
            action.setEnabled(free and is_open and group is not None)
        self.action_open_group_document.setEnabled(
            not self._closing and is_open and self._selected_id(self.group_members) is not None
        )  # a read: allowed while a change is pending
        code = self.codes.current_node()
        for action in (self.action_new_subcode, self.action_edit_code, self.action_move_code):
            action.setEnabled(free and is_open and code is not None)
        faithful = self._binding is not None and self._binding.faithful
        self.action_quote.setEnabled(free and is_open and faithful)
        self.action_quote_code.setEnabled(free and is_open and faithful and code is not None and code.is_codable)
        self.author_combo.setEnabled(free and is_open and self.author_combo.count() > 0)
        self.action_show_retrieval_tab.setEnabled(not self._closing and is_open and code is not None)  # a read
        self.include_subcodes.setEnabled(not self._closing and is_open and code is not None)  # a read
        readable = not self._closing and is_open  # the filter only reads: allowed while a change is pending
        self.action_filter_documents.setEnabled(readable)
        self.action_clear_filter.setEnabled(readable and not self._filter.is_empty)
        self.filter_button.setEnabled(readable)
        self.action_filter_retrieval.setEnabled(readable)  # the retrieval filter only reads as well
        self.action_clear_retrieval_filter.setEnabled(readable and not self._retrieval_filter.is_empty)
        self.action_retrieval_details.setEnabled(readable)  # reads the window's own state only
        self.action_export_retrieval.setEnabled(self._exportable_retrieval() is not None)  # Stage A9.4
        self.retrieval_filter_button.setEnabled(readable)
        # Stage A8.3: memos and quotation comments
        self.action_show_memos.setEnabled(not self._closing)
        self.memos_menu_button.setEnabled(not self._closing)
        self.action_new_memo.setEnabled(free and is_open)
        self.action_document_memos.setEnabled(readable and self._selected_document_id() is not None)
        self.action_code_memos.setEnabled(readable and code is not None)
        active_quotation = self._active_quotation_view()
        self.action_quotation_memos.setEnabled(readable and active_quotation is not None)
        self.action_quotation_comment.setEnabled(free and is_open and active_quotation is not None)
        self.action_delete_memo.setEnabled(
            free and is_open and self.memos_panel.mode == "loaded" and self.memos_panel.loaded_detail is not None
        )
        self.memos_panel.set_project_state(project_open=is_open, busy=self._closing or self.change_pending)
        self.action_export_memo.setEnabled(
            free and is_open and self.memos_panel.mode == "loaded" and self.memos_panel.loaded_detail is not None
        )
        self.action_export_all_memos.setEnabled(free and is_open)
        self.action_export_refi_qda.setEnabled(free and is_open)
        self.export_menu_button.setEnabled(readable)
        if hasattr(self, "action_licenses"):
            self.action_licenses.setEnabled(not self._closing)
        # Stage A10.3: full-corpus search tab
        self.action_show_search.setEnabled(not self._closing)
        self.search_menu_button.setEnabled(not self._closing)
        self.search_panel.set_project_state(
            project_open=is_open, closing=self._closing, busy=self._closing or self.change_pending
        )
        exportable_search = self._exportable_search()
        can_export_search = exportable_search is not None and not exportable_search.is_empty
        self.action_export_search.setEnabled(can_export_search)
        self.search_panel.set_export_enabled(can_export_search)
        # Stage A11.3: comparative retrieval tab
        self.action_show_comparison.setEnabled(not self._closing)
        self.comparison_menu_button.setEnabled(not self._closing)
        self.action_configure_comparison.setEnabled(readable)
        self.action_clear_comparison.setEnabled(readable and self._comparison_query is not None)
        self.action_compare_code.setEnabled(readable and code is not None)
        self.comparison_panel.set_project_state(
            project_open=is_open, closing=self._closing, busy=self._closing or self.change_pending
        )
        exportable_comp = self._exportable_comparison()
        can_export_comp = exportable_comp is not None and not exportable_comp.is_empty
        self.action_export_comparison.setEnabled(can_export_comp)
        self.comparison_panel.set_export_enabled(can_export_comp)

    def show_document_tab(self) -> None:
        """Activate the document viewer tab in the centre tab host (Stage A9.6)."""
        self.center_tabs.setCurrentWidget(self.text_view)

    def show_retrieval_tab(self, *, focus_list: bool = False) -> None:
        """Activate the single coded-quotation retrieval tab (Stage A9.6).

        Never creates a second retrieval tab, preserving the single-submitter, single-FIFO-worker ordering assumption
        accepted in A9.5.
        """
        assert self.center_tabs.indexOf(self.retrieval_panel) == 1
        self.center_tabs.setCurrentWidget(self.retrieval_panel)
        if focus_list and self.coded_quotations.isVisible() and self.coded_quotations.isEnabled():
            self.coded_quotations.setFocus(Qt.FocusReason.OtherFocusReason)

    def _focus_active_center_tab(self, current: QWidget) -> None:
        """Move focus onto the active central tab page so focus is never left stranded on an invisible widget."""
        if current is self.text_view:
            self.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
        elif current is self.retrieval_panel:
            if self.coded_quotations.isVisible() and self.coded_quotations.isEnabled():
                self.coded_quotations.setFocus(Qt.FocusReason.OtherFocusReason)
        elif current is self.memos_panel:
            if self.memos_panel.isVisible():
                self.memos_panel.focus_default()
        elif current is self.search_panel and self.search_panel.isVisible():
            self.search_panel.focus_query()
        elif current is self.comparison_panel and self.comparison_panel.isVisible():
            self.comparison_panel.focus_default()
        after = QApplication.focusWidget() or self.focusWidget()
        if after is None or not after.isVisible() or (after is not current and not current.isAncestorOf(after)):
            self.center_tabs.tabBar().setFocus(Qt.FocusReason.OtherFocusReason)

    def _center_tab_changed(self, index: int) -> None:
        if self.is_memos_tab_active() and self._project_open and not self._closing and not self._memos_loaded_once:
            self._reload_memos()
        self._update_actions()
        focused = QApplication.focusWidget() or self.focusWidget()
        current = self.center_tabs.currentWidget()
        if (
            focused is not None
            and focused is not self.center_tabs.tabBar()
            and self.center_tabs.isAncestorOf(focused)
            and focused is not current
            and not current.isAncestorOf(focused)
        ):
            self._focus_active_center_tab(current)
        if index != self._last_center_tab_index:
            self._last_center_tab_index = index
            if 0 <= index < self.center_tabs.count() and self.center_tabs.isVisible():
                accessibility.announce(
                    self.center_tabs,
                    messages.active_tab_announcement(self.center_tabs.tabText(index)),
                    assertive=False,
                )

    def show_memos_tab(self, *, focus_widget: bool = False) -> None:
        """Activate the single non-closable Memos central tab at index 2 (Stage A8.3; Ctrl+M)."""
        assert self.center_tabs.indexOf(self.memos_panel) == 2
        self.center_tabs.setCurrentWidget(self.memos_panel)
        if self._project_open and not self._closing and not self._memos_loaded_once:
            self._reload_memos()
        if focus_widget and self.memos_panel.isVisible():
            self.memos_panel.focus_default()

    def show_search_tab(self, *, focus_query: bool = False) -> None:
        """Activate the single non-closable Search central tab at index 3 (Stage A10.3; Ctrl+Shift+F / Ctrl+F)."""
        assert self.center_tabs.indexOf(self.search_panel) == 3
        self.center_tabs.setCurrentWidget(self.search_panel)
        if focus_query and self.search_panel.isVisible():
            self.search_panel.focus_query()

    def show_comparison_tab(self, *, focus_widget: bool = False) -> None:
        """Activate the single non-closable Comparison central tab at index 4 (Stage A11.3; Ctrl+Shift+R)."""
        assert self.center_tabs.indexOf(self.comparison_panel) == 4
        self.center_tabs.setCurrentWidget(self.comparison_panel)
        if focus_widget and self.comparison_panel.isVisible():
            self.comparison_panel.focus_default()

    def is_retrieval_tab_active(self) -> bool:
        """Whether the single coded-quotation retrieval tab is currently active."""
        return self.center_tabs.currentWidget() is self.retrieval_panel

    def is_memos_tab_active(self) -> bool:
        """Whether the central Memos tab (index 2) is currently active."""
        return self.center_tabs.currentWidget() is self.memos_panel

    def is_search_tab_active(self) -> bool:
        """Whether the central Search tab (index 3) is currently active."""
        return self.center_tabs.currentWidget() is self.search_panel

    def is_comparison_tab_active(self) -> bool:
        """Whether the central Comparison tab (index 4) is currently active."""
        return self.center_tabs.currentWidget() is self.comparison_panel

    def _sync_banner_icon(self) -> None:
        text = self.banner.text().strip()
        if self.banner_kind == "none" or not text:
            self.banner_icon.clear()
            self.banner_icon.setVisible(False)
            self.banner_icon.setAccessibleName("")
            self.banner_icon.setToolTip("")
            return
        if self.banner_kind in ("error", "refusal"):
            pixmap_kind = QStyle.StandardPixmap.SP_MessageBoxCritical
            severity = messages.BANNER_SEVERITY_ERROR
        elif self.banner_kind in ("warning", "partial"):
            pixmap_kind = QStyle.StandardPixmap.SP_MessageBoxWarning
            severity = messages.BANNER_SEVERITY_WARNING
        else:
            pixmap_kind = QStyle.StandardPixmap.SP_MessageBoxInformation
            severity = messages.BANNER_SEVERITY_INFO
        side = max(12, min(32, self.banner.fontMetrics().height()))
        self.banner_icon.setFixedSize(side, side)
        self.banner_icon.setPixmap(self.style().standardIcon(pixmap_kind).pixmap(side, side))
        self.banner_icon.setAccessibleName(severity)
        self.banner_icon.setToolTip(severity)
        self.banner_icon.setVisible(True)

    def _sync_memos_bar_button_heights(self) -> None:
        if not hasattr(self, "_memos_bar"):
            return
        ref_button: QWidget | None = self._memos_bar.widgetForAction(self.action_quotation_comment)
        if ref_button is None:
            return
        target_height = ref_button.sizeHint().height()
        for button in (
            self.memos_menu_button,
            self.search_menu_button,
            self.comparison_menu_button,
            self.export_menu_button,
        ):
            button.setFixedHeight(target_height)
            button.updateGeometry()

    def _sync_retrieval_heading_height(self) -> None:
        if not hasattr(self, "_retrieval_heading_label"):
            return
        probe = QLabel(self._retrieval_heading_title)
        probe.setFont(self._retrieval_heading_label.font())
        height = max(probe.sizeHint().height(), self._retrieval_heading_label.fontMetrics().height())
        for widget in (
            self._retrieval_heading_label,
            self.retrieval_filter_summary,
            self.retrieval_filter_button,
        ):
            widget.setFixedHeight(height)
            widget.updateGeometry()

    def _sync_attribute_table_columns(self) -> None:
        if hasattr(self, "doc_attribute_table"):
            self.doc_attribute_table.setColumnWidth(0, scaled_px(self.doc_attribute_table.fontMetrics(), 250))

    def _refresh_font_metrics(self) -> None:
        if self._closing or not hasattr(self, "attribute_hint"):
            return
        self._fixed_hint(self.attribute_hint)
        self._fixed_hint(self.doc_attribute_hint)
        self._sync_retrieval_heading_height()
        self._sync_memos_bar_button_heights()
        self._sync_banner_icon()
        self._sync_attribute_table_columns()
        self.context_preview.refresh_theme()
        self.search_panel.refresh_metrics()
        self.comparison_panel.refresh_metrics()

    def _on_contrast_preference_changed(self, _preference: Qt.ContrastPreference) -> None:
        self._refresh_theme_visuals()

    def _refresh_theme_visuals(self) -> None:
        if self._closing or not hasattr(self, "text_view") or not hasattr(self, "context_preview"):
            return
        self._sync_selection_palette_for_theme()
        self._render_highlights()
        self._sync_banner_icon()
        self.codes.refresh_swatches()
        theme_palette = QPalette(self.palette())
        self._refresh_quotation_swatches(theme_palette)
        self.quotation_popover.refresh_theme(theme_palette)
        self.memos_panel.refresh_theme()
        self.search_panel.refresh_theme()
        self.context_preview.refresh_theme()

    def changeEvent(self, event: QEvent) -> None:  # Qt override
        super().changeEvent(event)
        kind = event.type()
        if kind in (
            QEvent.Type.ApplicationPaletteChange,
            QEvent.Type.PaletteChange,
            QEvent.Type.StyleChange,
        ):
            self._refresh_theme_visuals()
        if kind in (
            QEvent.Type.FontChange,
            QEvent.Type.ApplicationFontChange,
            QEvent.Type.StyleChange,
        ):
            self._refresh_font_metrics()

    def _show(self, kind: str, text: str) -> None:
        self.banner_kind = kind
        self.banner.setText(text)
        self.banner.setAccessibleDescription(text)
        self._sync_banner_icon()
        if kind != "none" and text.strip():
            accessibility.announce(
                self.banner,
                text,
                assertive=kind in ("error", "refusal", "warning", "partial"),
            )

    @staticmethod
    def _error_text(error: ErrorInfo) -> str:
        if error.category == "internal":
            return messages.internal_text(error.code)
        return messages.refusal_text(
            error.code, error.reason, error.refusal_kind, reached_version=error.reached_version
        )

    def _show_error(self, error: ErrorInfo) -> None:
        self._show("error" if error.category == "internal" else "refusal", self._error_text(error))

    # --- project ---------------------------------------------------------------------------------------------------

    def new_project(self) -> None:
        if not self._may_start_change() or self._project_open:
            return
        answer = self._run_modal_prompt(lambda: self.prompts.new_project(self), require_project=False)
        if answer is not None:
            path, name, author = answer
            self._submit(CreateProject(path, name, author), self._project_opened)

    def open_project(self) -> None:
        if not self._may_start_change() or self._project_open:
            return
        path = self._run_modal_prompt(lambda: self.prompts.open_project(self), require_project=False)
        if path is not None:
            self._submit(OpenProject(path), self._open_replied)

    def _open_replied(self, value: object) -> None:
        """The reply to ``OpenProject``: an opened project, or an older one that needs the user's consent first."""
        if isinstance(value, MigrationNeeded):
            self._offer_migration(value)
        else:
            self._project_opened(value)

    def _offer_blocked(self) -> bool:
        return self._closing or self._project_open or self.change_pending

    def _offer_migration(self, needed: MigrationNeeded) -> None:
        """Ask before migrating (Stage A7.2c). Nothing is changed, backed up or opened until the user agrees;
        declining leaves the project untouched and closed. The migration itself is one lifecycle request, so the
        window's one-change-at-a-time rule and its generation protect it like any other project change.
        """
        if self._offer_blocked():
            return
        agreed = self._run_modal_prompt(
            lambda: self.prompts.confirm_migration(
                self, messages.migration_consent_text(needed.from_version, needed.to_version)
            ),
            require_project=False,
        )
        if self._offer_blocked():  # the world moved while the question was open
            return
        if not agreed:
            self._show("info", messages.MIGRATION_DECLINED)
            return
        self._submit(MigrateAndOpenProject(needed.path), self._project_opened, self._migration_failed)

    def _migration_failed(self, error: ErrorInfo) -> None:
        """A refused or failed migration: say so; nothing is open. An error that arrives after a project is open
        (it cannot be this request's) never replaces the state of that project."""
        if self._project_open:
            return
        self._show_error(error)

    def _project_opened(self, value: object) -> None:
        assert isinstance(value, ProjectOpened)
        self._project_open = True
        self.show_document_tab()
        self._reset_filter()  # a project always starts unfiltered (the filter is session state)
        self._reset_retrieval_filter()  # and so does the retrieval of coded quotations
        self.status_label.setText(f"Proyecto abierto: {value.project_name}")
        notes: list[str] = []
        if value.migration is not None:  # shown only now: migration and every verification have completed
            notes.append(messages.migration_done_text(value.migration.backup_file_name))
        notes.extend(messages.backup_warning_text(w) for w in value.warnings)
        self._show("warning" if value.warnings else ("info" if notes else "none"), " ".join(notes))
        self._reload_opened_project_views()

    def _reload_opened_project_views(self) -> None:
        """Reload every project-scoped surface after opening, creating or restoring a project."""
        self._reload_documents()
        self._reload_codes()
        self._reload_authors()
        self._reload_groups()
        self._reload_attributes()
        self._memos_loaded_once = False
        self._reset_search(project_open=True)
        self._reset_comparison(project_open=True)

    def restore_backup(self) -> None:
        """List verified backups, ask for one and an explicit confirmation, then restore it (Tier A1)."""
        if not self._may_start_change() or not self._project_open or self._restore_flow_active:
            return

        def start() -> None:
            if not self._project_open or self._closing or self.change_pending or self._restore_flow_active:
                return
            self._restore_flow_active = True
            self._backup_listing_seq += 1
            seq = self._backup_listing_seq
            self._update_actions()
            submitted = self._submit(
                LoadBackups(),
                lambda value: self._backups_loaded(seq, value),
                lambda error: self._backups_failed(seq, error),
            )
            if submitted is None:
                self._restore_flow_active = False
                self._update_actions()

        self._guard_unsaved_memo(start)

    def _backups_loaded(self, seq: int, value: object) -> bool:
        if seq != self._backup_listing_seq or self._closing or not self._project_open:
            self._restore_flow_active = False
            self._update_actions()
            return False
        assert isinstance(value, tuple)
        backups = tuple(entry for entry in value if isinstance(entry, BackupSummary))
        confirmed_file: str | None = None
        try:
            chosen = self._run_modal_prompt(lambda: self.prompts.choose_backup_restore(self, backups))
            if chosen is not None and not self._closing and self._project_open and not self.change_pending:
                agreed = self._run_modal_prompt(
                    lambda: self.prompts.confirm_restore_backup(self, messages.restore_confirmation_text(chosen))
                )
                if agreed and not self._closing and self._project_open and not self.change_pending:
                    confirmed_file = chosen
                elif not agreed:
                    self._show("info", messages.RESTORE_CANCELLED)
        finally:
            if confirmed_file is None:
                self._restore_flow_active = False
                self._update_actions()
        if confirmed_file is not None:
            submitted = self._submit(RestoreBackup(confirmed_file), self._project_restored, self._restore_failed)
            if submitted is None:
                self._restore_flow_active = False
                self._update_actions()
        return True

    def _backups_failed(self, seq: int, error: ErrorInfo) -> bool:
        if seq != self._backup_listing_seq:
            return False
        self._restore_flow_active = False
        self._update_actions()
        self._show(
            "error" if error.category == "internal" or error.integrity else "refusal",
            messages.backup_restore_error_text(error, error.reason),
        )
        return True

    def _project_restored(self, value: object) -> None:
        """The reply to ``RestoreBackup``: reset project views and show the restored project (Tier A1)."""
        self._restore_flow_active = False
        assert isinstance(value, ProjectRestored)
        self._clear_project_surfaces()
        self._project_open = True
        self.show_document_tab()
        self._reset_filter()
        self._reset_retrieval_filter()
        self.status_label.setText(f"Proyecto abierto: {value.project_name}")
        notes = [messages.backup_restored_text(value.restored_file_name, value.preserved_backup_file_name)]
        notes.extend(messages.backup_warning_text(w) for w in value.warnings)
        self._show("warning" if value.warnings else "info", " ".join(notes))
        self._reload_opened_project_views()

    def _restore_failed(self, error: ErrorInfo) -> None:
        self._restore_flow_active = False
        if error.project_closed:
            self._project_closed(None)
        self._show(
            "error" if error.category == "internal" or error.integrity else "refusal",
            messages.backup_restore_error_text(error, error.reason, project_closed=error.project_closed),
        )
        self._update_actions()

    def close_project(self) -> None:
        if not self._may_start_change() or not self._project_open:
            return

        def submit_close() -> None:
            self._submit(CloseProject(), self._project_closed)

        self._guard_unsaved_memo(submit_close)

    def _clear_project_surfaces(self) -> None:
        """Clear every project-scoped surface without announcing a close (used by close and restore)."""
        self._project_open = False
        self._dismiss_memo_evidence_dialog()
        self._dismiss_comparison_context_dialog()
        self._dismiss_refi_report_dialog()
        self._clear_memos()
        self._binding = None
        self._document_request = None
        self._quotations = {}
        self._acting_author = None
        self._recent_code_ids = []
        self._coded = {}
        self._coded_matches = {}
        self._retrieval_seq += 1  # replies still on their way belong to the closed project
        self.include_subcodes.blockSignals(True)
        self.include_subcodes.setChecked(False)  # the toggle is session state: a new project starts unchecked
        self.include_subcodes.blockSignals(False)
        self.coded_counts.show_counts("")
        self._document_names = {}
        self._target = None
        self._reset_search(project_open=False)
        self._reset_comparison(project_open=False)
        self._reset_filter()  # criteria, options and results go with the project; replies on their way are obsolete
        self._reset_retrieval_filter()  # the same for the retrieval filter and its options
        for widget in (self.documents, self.document_quotations, self.coded_quotations):
            widget.blockSignals(True)
            widget.clear()
            widget.blockSignals(False)
        self.codes.clear_codes()
        self._clear_groups()  # also invalidates every groups request still on its way
        self._clear_attributes()  # and every attribute request, for the definitions and for the document
        self._clear_document_attributes()
        self.author_combo.blockSignals(True)
        self.author_combo.clear()
        self.author_combo.blockSignals(False)
        self._hide_quotation_popover()
        self._restore_selection_palette()
        self.text_view.set_active_range(None)
        self._quotation_colors = {}
        self._last_quotation_color = None
        self.text_view.setExtraSelections([])
        self.text_view.clear()
        self.show_document_tab()
        self.context_preview.show_empty()  # no quotation context outlives its project (Stage A9.3c2b1)
        self._show_attributes_page()  # also invalidates every context request (Stage A9.3c2b2)

    def _project_closed(self, _value: object) -> None:
        self._clear_project_surfaces()
        self.status_label.setText("Sin proyecto abierto")
        self._update_filter_summary()
        self._show("info", "Proyecto cerrado.")

    # --- documents -------------------------------------------------------------------------------------------------

    def import_document(self) -> None:
        if not self._may_start_change() or not self._project_open:
            return
        path = self._run_modal_prompt(lambda: self.prompts.import_document(self))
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
        self._retrieval_inputs_changed()  # a new document may enter the retrieval filter's scope

    def _reload_documents(self, select: DocumentId | None = None) -> None:
        self._submit(LoadDocuments(), lambda value: self._documents_loaded(value, select))
        self._filter_inputs_changed()  # a new or changed document may enter or leave an active filter

    def _documents_loaded(self, value: object, select: DocumentId | None) -> None:
        assert isinstance(value, tuple)
        self.documents.blockSignals(True)
        self.documents.clear()
        self._document_names = {}
        for summary in value:
            assert isinstance(summary, DocumentSummary)
            self._document_names[summary.document_id] = summary.name
            self.documents.addItem(_item(summary.name, summary.document_id))
        self.documents.blockSignals(False)
        self._documents_known = True
        self._show_filter_rows()  # the list is always complete; an active filter only hides rows
        if select is not None:
            for row in range(self.documents.count()):
                if self.documents.item(row).data(ID_ROLE) == select:
                    self.documents.setCurrentRow(row)
        else:
            self._reload_document_attributes(new_document=True)  # the list was rebuilt without a selection

    def _document_selected(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        if self._target is not None and (current is None or current.data(ID_ROLE) != self._target[0]):
            self._target = None  # the user chose another document: an earlier navigation request is abandoned
        if self._range_target is not None and (current is None or current.data(ID_ROLE) != self._range_target[0]):
            self._range_target = None  # the user chose another document: an earlier search jump is abandoned
        self._search_highlight = None
        self._hide_quotation_popover()
        self._restore_selection_palette()
        self._binding = None  # any earlier selection is stale from now on
        self._document_request = None
        self._quotations = {}
        self._show_filter_rows()  # the chosen row stays visible; the row that was left may hide again
        self._reload_document_attributes(new_document=True)  # its own request; stale replies are discarded by identity
        self.text_view.set_active_range(None)
        self.text_view.setExtraSelections([])
        self.text_view.clear()
        self.document_quotations.blockSignals(True)
        self.document_quotations.clear()
        self.document_quotations.blockSignals(False)
        self._update_actions()
        if current is None:
            return
        self.show_document_tab()
        token: list[int | None] = []
        token.append(
            self._submit(
                LoadDocument(DocumentId(str(current.data(ID_ROLE)))), lambda v: self._document_loaded(token, v)
            )
        )
        self._document_request = token[0]

    def _document_loaded(self, token: list[int | None], value: object) -> bool:
        assert isinstance(value, DocumentLoaded)
        if not token or token[0] is None or token[0] != self._document_request:
            return False  # the user moved on to another document meanwhile
        self._binding = DisplayedDocument.show(self.text_view, value.revision)
        if not self._binding.faithful:
            self._show("warning", messages.DISPLAY_PROBLEM)
        self._fill_document_quotations(value.quotations)
        self._apply_target()
        self._apply_range_target()
        return True

    def _fill_document_quotations(self, quotations: object, select: QuotationId | None = None) -> None:
        assert isinstance(quotations, tuple)
        keep = select if select is not None else self._selected_id(self.document_quotations)
        self._quotations = {}
        self.document_quotations.blockSignals(True)
        self.document_quotations.clear()
        for view in quotations:
            assert isinstance(view, QuotationView)
            self._quotations[view.quotation_id] = view
            color = self._quotation_color_for(view)
            entry = _item(_quotation_label(view), view.quotation_id)
            entry.setData(QUOTATION_COLOR_ROLE, color)
            entry.setIcon(self._quotation_swatch(color))
            if view.comment:
                entry.setToolTip(f"{messages.QUOTATION_COMMENT_TITLE}: {view.comment}")
            self.document_quotations.addItem(entry)
        self.document_quotations.blockSignals(False)
        for row in range(self.document_quotations.count()):
            if self.document_quotations.item(row).data(ID_ROLE) == keep:
                self.document_quotations.setCurrentRow(row)  # navigates and highlights
                return
        self._render_highlights()
        self._sync_popover_for_selection()
        self._update_actions()

    def _reload_quotations(self, document_id: DocumentId, select: QuotationId | None = None) -> None:
        self._submit(LoadQuotations(document_id), lambda value: self._quotations_reloaded(document_id, value, select))

    def _quotations_reloaded(self, document_id: DocumentId, value: object, select: QuotationId | None) -> bool:
        binding = self._binding
        if binding is None or binding.document_id != document_id or not binding.is_current(self.text_view):
            return False  # another document is on screen now
        self._fill_document_quotations(value, select)
        return True

    # --- document filter of the navigator (Stage A7.6) ---------------------------------------------------------------

    def _build_documents_heading(self) -> QHBoxLayout:
        """The heading of the document list in one row: the title, the one-line filter summary and the **Filtros**
        button with its menu. No second tool bar and no second button row: the row adds a few pixels of height and
        no minimum width (the summary is elided and ignores its text for sizing)."""
        self.action_filter_documents = self._plain_action(messages.FILTER_DOCUMENTS, self.open_filter_dialog)
        self.action_clear_filter = self._plain_action(messages.CLEAR_FILTERS, self.clear_filters)
        self.filter_summary = ElidedLabel("")
        self.filter_summary.setObjectName("filterSummary")
        self.filter_button = QToolButton()
        self.filter_button.setObjectName("filterButton")
        self.filter_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.filter_button.setText(messages.FILTERS_BUTTON)
        self.filter_button.setToolTip(messages.FILTERS_BUTTON_HINT)
        self.filter_button.setAccessibleName(messages.FILTERS_BUTTON)
        self.filter_button.setAccessibleDescription(messages.FILTERS_BUTTON_HINT)
        self.filter_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.filter_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.filter_button.setAutoRaise(True)
        menu = QMenu(self.filter_button)
        menu.addAction(self.action_filter_documents)
        menu.addAction(self.action_clear_filter)
        self.filter_button.setMenu(menu)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        docs_heading = ElidedLabel("Documentos", natural=True)
        docs_heading.setBuddy(self.documents)
        row.addWidget(docs_heading)  # shrinkable: the row adds no minimum width
        row.addWidget(self.filter_summary, 1)
        row.addWidget(self.filter_button)
        return row

    def _reset_filter(self) -> None:
        """No criteria, no options, no results; every filter reply still on its way becomes obsolete."""
        self._filter = EMPTY_FILTER
        self._filter_state = "none"
        self._filter_matches = frozenset()
        self._visible_ids = None
        self._filter_options = None
        self._filter_options_seq += 1
        self._filter_results_seq += 1
        self._filter_dialog_wanted = False
        self._filter_dialog_invoker = None
        self._filter_results_stale = False
        self._documents_known = False
        self._update_filter_summary()

    def clear_filters(self) -> None:
        """Remove every criterion: the whole list is shown again. Nothing is asked of the worker."""
        if self._closing or not self._project_open or self._filter.is_empty:
            return
        self._apply_filter(EMPTY_FILTER)

    def open_filter_dialog(self) -> None:
        """Ask for the options as they are stored now, then let the person choose (Stage A7.6). A read: allowed while a
        change is pending. The dialog survives a refresh that overtakes its options request."""
        if self._closing or not self._project_open:
            return
        self._filter_dialog_invoker = QApplication.focusWidget() or self.focusWidget()
        self._filter_dialog_wanted = True
        self._request_filter_options()

    def _request_filter_options(self) -> None:
        self._filter_options_seq += 1
        seq = self._filter_options_seq  # this request's identity
        self._submit(
            LoadFilterOptions(),
            lambda value: self._filter_options_loaded(seq, value),
            lambda error: self._filter_options_failed(seq, error),
        )

    def _filter_options_loaded(self, seq: int, value: object) -> bool:
        if seq != self._filter_options_seq or not self._project_open:
            return False  # a newer request exists (or the project was closed): this reply is obsolete
        assert isinstance(value, DocumentFilterOptions)
        previous, self._filter_options = self._filter_options, value
        pruned = self._filter.restricted_to(value.group_ids, value.attribute_ids)
        if pruned != self._filter:  # a referenced group or attribute is gone: remove its condition, explicitly
            self._announce_removed_conditions(previous or value, self._filter, pruned)
            self._apply_filter(pruned)
        elif self._filter_results_stale:
            self._apply_filter(self._filter)  # something the filter depends on changed: ask again, once
        self._update_filter_summary()  # names may have changed
        if self._filter_dialog_wanted:
            self._filter_dialog_wanted = False
            invoker, self._filter_dialog_invoker = self._filter_dialog_invoker, None
            self._choose_filter(value, invoker)
        return True

    def _filter_options_failed(self, seq: int, error: ErrorInfo) -> bool | None:
        if seq != self._filter_options_seq:
            return False
        self._filter_dialog_wanted = False
        self._filter_dialog_invoker = None
        if not self._filter.is_empty and self._filter_results_stale:
            self._set_filter_failed()  # the refresh the filter needed did not happen: do not pretend it did
        self._show("error" if error.category == "internal" else "refusal", messages.filter_error_text(error))
        return None

    def _choose_filter(self, options: DocumentFilterOptions, invoker: QWidget | None = None) -> None:
        """Show the dialog for fresh options (with a selected value that nobody holds any more listed at count 0)."""
        generation = self._generation
        offered = include_selected(options, self._filter)
        chosen = self._run_modal_prompt(
            lambda: self.prompts.choose_document_filter(self, offered, self._filter),
            invoker=invoker,
        )
        if chosen is None or self._closing or not self._project_open or generation != self._generation:
            return  # cancelled, or the project changed while the dialog was open
        if chosen != self._filter or self._filter_state == "failed":  # the same criteria again retries a failed one
            self._apply_filter(chosen)

    def _announce_removed_conditions(
        self, known: DocumentFilterOptions, before: DocumentFilter, after: DocumentFilter
    ) -> None:
        groups = {group.group_id: group.name for group in known.groups}
        attributes = {attribute.attribute_id: attribute.name for attribute in known.attributes}
        removed: list[str] = []
        for group_id in sorted(before.group_ids - after.group_ids):
            name = groups.get(group_id)
            removed.append(f"el grupo \u00ab{name}\u00bb" if name is not None else "un grupo")
        for attribute_id in before.attribute_ids:
            if attribute_id not in after.attribute_ids:
                name = attributes.get(attribute_id)
                removed.append(f"el atributo \u00ab{name}\u00bb" if name is not None else "un atributo")
        current = self.banner.text() if self.banner_kind in ("info", "none") else ""
        self._show("info", f"{current} {messages.filter_removed_text(removed)}".strip())

    def _apply_filter(self, criteria: DocumentFilter) -> None:
        """Make ``criteria`` the active filter. An empty one restricts nothing and asks for nothing; any other asks for
        its results. Every call advances the results sequence, so the answer to an earlier call is obsolete."""
        self._filter = criteria
        self._filter_results_seq += 1
        seq = self._filter_results_seq  # this request's identity
        self._filter_results_stale = False
        if criteria.is_empty:
            self._filter_state = "none"
            self._filter_matches = frozenset()
            self._visible_ids = None
            self._show_filter_rows()
            self._update_actions()
            return
        self._filter_state = "pending"  # the rows stay as they are until the answer arrives
        self._update_filter_summary()
        self._update_actions()
        self._submit(
            LoadFilteredDocuments(criteria),
            lambda value: self._filter_results_loaded(seq, criteria, value),
            lambda error: self._filter_results_failed(seq, criteria, error),
        )

    def _filter_inputs_changed(self) -> None:
        """Groups, memberships, attributes, values or documents changed: an active filter must be recomputed. Nothing
        is asked while no filter is active. The options come first (they remove conditions whose group or attribute is
        gone), then the results are asked for once."""
        if self._filter.is_empty or not self._project_open or self._closing:
            return
        self._filter_results_stale = True
        self._filter_state = "pending"
        self._update_filter_summary()
        self._request_filter_options()

    def _filter_current(self, seq: int, criteria: DocumentFilter) -> bool:
        return (
            seq == self._filter_results_seq
            and criteria == self._filter
            and self._project_open
            and not self._filter.is_empty
        )

    def _filter_results_loaded(self, seq: int, criteria: DocumentFilter, value: object) -> bool:
        if not self._filter_current(seq, criteria):
            return False  # not the newest request, other criteria are active now, or the project is closed
        assert isinstance(value, FilteredDocuments)
        self._filter_state = "ready"
        self._filter_matches = frozenset(value.document_ids)
        self._visible_ids = self._filter_matches
        self._show_filter_rows()
        self._update_actions()
        return True

    def _filter_results_failed(self, seq: int, criteria: DocumentFilter, error: ErrorInfo) -> bool | None:
        if not self._filter_current(seq, criteria):
            return False
        self._set_filter_failed()
        self._show("error" if error.category == "internal" else "refusal", messages.filter_error_text(error))
        if error.code == "REFERENCE_NOT_FOUND":
            self._request_filter_options()  # the options tell which group or attribute is gone; it is then removed
        return None

    def _set_filter_failed(self) -> None:
        """The current criteria could not be applied: nothing is shown as if it were filtered, and nothing as if it
        were not (every row hides except the open document)."""
        self._filter_state = "failed"
        self._filter_matches = frozenset()
        self._visible_ids = frozenset()
        self._show_filter_rows()
        self._update_actions()

    def _show_filter_rows(self) -> None:
        """Show or hide the rows of the (always complete) document list. A row shows if it passed the filter; the open
        document always shows, and when the filter is ready and it did not pass it is marked **Fuera del filtro** (it
        is not counted). Hidden rows are never removed, so every project document stays reachable."""
        current = self._selected_id(self.documents)
        self.documents.blockSignals(True)
        for row in range(self.documents.count()):
            item = self.documents.item(row)
            document_id = str(item.data(ID_ROLE))
            passed = self._visible_ids is None or document_id in self._visible_ids
            outside = not passed and document_id == current and self._filter_state == "ready"
            label = messages.document_row_label(self._document_names.get(document_id, item.text()), outside=outside)
            if item.text() != label:
                item.setText(label)
            item.setToolTip(messages.OUTSIDE_FILTER_TIP if outside else "")
            self.documents.setRowHidden(row, not (passed or document_id == current))
        self.documents.blockSignals(False)
        self._update_filter_summary()

    def _filter_description(self) -> str:
        """The active criteria in words (the summary's tooltip): names come from the options last loaded, so a renamed
        group or attribute shows its new name."""
        options = self._filter_options
        if options is None or self._filter.is_empty:
            return ""
        groups = {group.group_id: group.name for group in options.groups}
        attributes = {attribute.attribute_id: attribute for attribute in options.attributes}
        parts: list[str] = []
        names = sorted(groups.get(group_id, "?") for group_id in self._filter.group_ids)
        if names:
            parts.append(f"Grupos: {', '.join(names)}")
        for condition in self._filter.conditions:
            attribute = attributes.get(condition.attribute_id)
            kind = str(attribute.value_type) if attribute is not None else "text"
            shown = sorted(messages.attribute_value_display(kind, value) for value in condition.values)
            if condition.include_missing:
                shown.append(messages.NO_VALUE_CHECK)
            parts.append(f"{attribute.name if attribute is not None else '?'}: {', '.join(shown)}")
        return "; ".join(parts)

    def _update_filter_summary(self) -> None:
        """One line above the list: no filter, active with matches, active with none, updating, failed, or a project
        without documents (nothing while the project or its document list is not there yet)."""
        if not self._project_open or not self._documents_known:
            self.filter_summary.set_content("", "")
            return
        text = messages.filter_summary_text(self._filter_state, len(self._filter_matches), len(self._document_names))
        full = messages.filter_summary_tooltip(self._filter_state, len(self._filter_matches), len(self._document_names))
        self.filter_summary.set_content(text, self._filter_description(), full)

    # --- highlights and navigation (stored anchors only) -----------------------------------------------------------

    def _displayed_range(self, view: QuotationView) -> U16Range | None:
        """The widget range of a stored quotation, or ``None`` if it cannot be shown faithfully in this view."""
        binding = self._binding
        if binding is None or not binding.faithful or not binding.is_current(self.text_view):
            return None
        if view.document_id != binding.document_id or view.revision_id != binding.revision_id:
            return None  # another revision: never re-anchored
        if self.text_view.document().characterCount() - 1 != binding.position_map.u16_length:
            return None
        try:
            anchor = CpRange(view.revision_id, view.revision_text_sha256, view.start, view.end)
            return binding.position_map.range_to_u16(anchor)
        except PositionError, InvalidRangeError:
            return None

    def _displayed_anchor_range(self, document_id: DocumentId, anchor: CpRange) -> U16Range | None:
        """The widget range of an exact verified ``CpRange`` anchor, or ``None`` if it cannot be shown faithfully."""
        binding = self._binding
        if binding is None or not binding.faithful or not binding.is_current(self.text_view):
            return None
        if (
            document_id != binding.document_id
            or anchor.revision_id != binding.revision_id
            or anchor.text_sha256 != binding.text_sha256
        ):
            return None
        if self.text_view.document().characterCount() - 1 != binding.position_map.u16_length:
            return None
        try:
            return binding.position_map.range_to_u16(anchor)
        except PositionError, InvalidRangeError:
            return None

    def _extra_selection(self, start: int, end: int, fmt: QTextCharFormat) -> QTextEdit.ExtraSelection:
        cursor = QTextCursor(self.text_view.document())
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        extra = QTextEdit.ExtraSelection()
        extra.cursor = cursor
        extra.format = fmt
        return extra

    def _quotation_extra_selection(
        self, view: QuotationView, selected: str | None, pal: QPalette, high_contrast: bool
    ) -> QTextEdit.ExtraSelection | None:
        shown = self._displayed_range(view)
        if shown is None:
            return None
        kind: Literal["selected", "quotation"] = "selected" if view.quotation_id == selected else "quotation"
        fmt = theme.highlight_format(kind, pal, high_contrast=high_contrast)
        return self._extra_selection(shown.start, shown.end, fmt)

    def _search_extra_selection(self, pal: QPalette, high_contrast: bool) -> QTextEdit.ExtraSelection | None:
        if self._search_highlight is None:
            return None
        search_shown = self._displayed_anchor_range(*self._search_highlight)
        if search_shown is None:
            return None
        fmt = theme.highlight_format("search", pal, high_contrast=high_contrast)
        return self._extra_selection(search_shown.start, search_shown.end, fmt)

    def _sync_active_quotation_range(self, selected: str | None) -> None:
        view = self._quotations.get(selected or "")
        shown = None if view is None else self._displayed_range(view)
        if shown is None:
            self.text_view.set_active_range(None)
            return
        self.text_view.set_active_range(shown.start, shown.end)

    def _render_highlights(self) -> None:
        selected = self._selected_id(self.document_quotations)
        ordered = sorted(self._quotations.values(), key=lambda v: v.quotation_id == selected)  # selected last
        pal = self.text_view.palette()
        hc = theme.is_high_contrast(self.text_view)
        selections = [
            extra for view in ordered if (extra := self._quotation_extra_selection(view, selected, pal, hc)) is not None
        ]
        search_extra = self._search_extra_selection(pal, hc)
        if search_extra is not None:
            selections.append(search_extra)
        self.text_view.setExtraSelections(selections)
        self._sync_active_quotation_range(selected)
        self._position_quotation_popover()

    def _quotation_selected(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        self._restore_selection_palette()
        self._render_highlights()
        self._update_actions()
        self._sync_popover_for_selection()
        if current is None:
            return
        view = self._quotations.get(str(current.data(ID_ROLE)))
        shown = None if view is None else self._displayed_range(view)
        if shown is None:
            self._show("warning", messages.QUOTATION_NOT_SHOWN)
            return
        cursor = self.text_view.textCursor()
        cursor.setPosition(shown.end)  # bring the end, then the start, into view (multi-line quotations)
        self.text_view.setTextCursor(cursor)
        self.text_view.ensureCursorVisible()
        cursor.setPosition(shown.start)
        self.text_view.setTextCursor(cursor)
        self.text_view.ensureCursorVisible()

    # --- quotation clicking, popover and pastel colors (Issue #7) ----------------------------------------------------

    def _quotation_color_for(self, view: QuotationView) -> str:
        key = str(view.quotation_id)
        existing = self._quotation_colors.get(key)
        if existing is not None:
            return existing
        color = random_pastel_color(self._last_quotation_color)
        self._quotation_colors[key] = color
        self._last_quotation_color = color
        return color

    def quotation_color(self, quotation_id: QuotationId | str) -> str | None:
        return self._quotation_colors.get(str(quotation_id))

    def _quotation_swatch(self, color: str, palette: QPalette | None = None) -> QIcon:
        swatch_palette = self.document_quotations.palette() if palette is None else palette
        return theme.code_swatch(color, swatch_palette, self.devicePixelRatioF())

    def _refresh_quotation_list_swatches(self, widget: QListWidget, palette: QPalette) -> None:
        for row in range(widget.count()):
            item = widget.item(row)
            color = item.data(QUOTATION_COLOR_ROLE)
            if not isinstance(color, str):
                continue
            item.setIcon(self._quotation_swatch(color, palette))

    def _refresh_quotation_swatches(self, palette: QPalette) -> None:
        self._refresh_quotation_list_swatches(self.document_quotations, palette)
        self._refresh_quotation_list_swatches(self.coded_quotations, palette)

    def _active_document_quotation(self) -> QuotationView | None:
        identifier = self._selected_id(self.document_quotations)
        if identifier is None:
            return None
        return self._quotations.get(identifier)

    def _popover_code_items(self, view: QuotationView) -> tuple[PopoverCodeItem, ...]:
        items: list[PopoverCodeItem] = []
        for coding in view.codings:
            node = self.codes.node(coding.code_id)
            color = None if node is None else node.color
            items.append(PopoverCodeItem(coding.code_name, color))
        return tuple(items)

    def _hide_quotation_popover(self) -> None:
        self._popover_quotation_id = None
        if hasattr(self, "quotation_popover"):
            self.quotation_popover.hide()

    def _refresh_quotation_popover(self) -> None:
        view = self._active_document_quotation()
        if view is None:
            self._hide_quotation_popover()
            return
        label = messages.quotation_popover_label(view.start, view.end)
        color = self._quotation_colors.get(str(view.quotation_id))
        self.quotation_popover.set_content(label, color, self._popover_code_items(view))
        self._position_quotation_popover()

    def _show_quotation_popover(self, view: QuotationView) -> None:
        self._popover_quotation_id = view.quotation_id
        self._refresh_quotation_popover()
        self.quotation_popover.show()
        self.quotation_popover.raise_()
        self._position_quotation_popover()

    def _sync_popover_for_selection(self) -> None:
        if not self.quotation_popover.isVisible():
            return
        current = self._selected_id(self.document_quotations)
        if current is None:
            self._hide_quotation_popover()
            return
        if current != self._popover_quotation_id:
            self._hide_quotation_popover()
            return
        self._refresh_quotation_popover()

    def _position_quotation_popover(self) -> None:
        if not hasattr(self, "quotation_popover"):
            return
        if not self.quotation_popover.isVisible():
            return
        box = self.text_view.active_box()
        if box is None:
            return
        viewport = QRectF(self.text_view.viewport().rect())
        size = self.quotation_popover.size()
        self.quotation_popover.move(popover_position(box.bounding, size, viewport))

    def _quotation_at_position(self, pos: QPoint) -> QuotationView | None:
        position = self.text_view.cursorForPosition(pos).position()
        matches: list[tuple[int, QuotationView]] = []
        for view in self._quotations.values():
            shown = self._displayed_range(view)
            if shown is None:
                continue
            if shown.start <= position < shown.end:
                matches.append((shown.end - shown.start, view))
        if not matches:
            return None
        return min(matches, key=lambda item: item[0])[1]

    def _document_quotation_row(self, quotation_id: QuotationId) -> int:
        widget = self.document_quotations
        for row in range(widget.count()):
            if widget.item(row).data(ID_ROLE) == quotation_id:
                return row
        return -1

    def _set_document_quotation_selection(self, quotation_id: QuotationId) -> None:
        row = self._document_quotation_row(quotation_id)
        widget = self.document_quotations
        widget.blockSignals(True)
        if row < 0:
            widget.setCurrentRow(-1)
            widget.clearSelection()
        else:
            widget.setCurrentRow(row)
        widget.blockSignals(False)

    def _select_quotation_text_range(self, shown: U16Range) -> None:
        cursor = QTextCursor(self.text_view.document())
        cursor.setPosition(shown.start)
        cursor.setPosition(shown.end, QTextCursor.MoveMode.KeepAnchor)
        self.text_view.setTextCursor(cursor)

    def _selection_matches_shown(self, shown: U16Range) -> bool:
        cursor = self.text_view.textCursor()
        if not cursor.hasSelection():
            return False
        return cursor.selectionStart() == shown.start and cursor.selectionEnd() == shown.end

    def _active_text_selection_shown(self) -> U16Range | None:
        view = self._active_document_quotation()
        if view is None:
            return None
        shown = self._displayed_range(view)
        if shown is None:
            return None
        if not self._selection_matches_shown(shown):
            return None
        return shown

    def _apply_active_selection_palette(self) -> None:
        if self._selection_palette_backup is not None:
            return
        if theme.is_high_contrast(self.text_view):
            return
        palette = self.text_view.palette()
        backup = (
            QColor(palette.color(QPalette.ColorRole.Highlight)),
            QColor(palette.color(QPalette.ColorRole.HighlightedText)),
        )
        tokens = tokens_for_palette(palette)
        self._selection_palette_backup = backup
        self._selection_palette_customized = True
        palette.setColor(QPalette.ColorRole.Highlight, QColor(tokens.active_background))
        palette.setColor(QPalette.ColorRole.HighlightedText, palette.color(QPalette.ColorRole.Text))
        self.text_view.setPalette(palette)

    def _restore_selection_palette(self) -> None:
        backup = self._selection_palette_backup
        if backup is None:
            return
        self._selection_palette_backup = None
        self._selection_palette_customized = True
        palette = self.text_view.palette()
        palette.setColor(QPalette.ColorRole.Highlight, backup[0])
        palette.setColor(QPalette.ColorRole.HighlightedText, backup[1])
        self.text_view.setPalette(palette)

    def _sync_selection_palette_for_theme(self) -> None:
        if not self._selection_palette_customized:
            return
        self._selection_palette_backup = None
        self.text_view.setPalette(QPalette(self.palette()))
        if self._active_text_selection_shown() is None:
            return
        self._apply_active_selection_palette()

    def _collapse_text_selection(self) -> None:
        cursor = self.text_view.textCursor()
        if not cursor.hasSelection():
            return
        cursor.setPosition(cursor.selectionStart())
        self.text_view.setTextCursor(cursor)

    def _clear_active_quotation(self, *, collapse_selection: bool = False) -> None:
        if collapse_selection:
            self._collapse_text_selection()
        self._restore_selection_palette()
        self._hide_quotation_popover()
        widget = self.document_quotations
        widget.blockSignals(True)
        widget.setCurrentRow(-1)
        widget.clearSelection()
        widget.blockSignals(False)
        self._render_highlights()
        self._update_actions()

    def _activate_quotation_from_text(self, view: QuotationView, shown: U16Range) -> None:
        self._set_document_quotation_selection(view.quotation_id)
        self._select_quotation_text_range(shown)
        self._apply_active_selection_palette()
        self._render_highlights()
        self._update_actions()
        self._show_quotation_popover(view)

    def _handle_text_click(self, pos: QPoint) -> None:
        view = self._quotation_at_position(pos)
        if view is None:
            self._clear_active_quotation()
            return
        shown = self._displayed_range(view)
        if shown is None:
            self._clear_active_quotation()
            return
        self._activate_quotation_from_text(view, shown)

    def _handle_selection_started(self) -> None:
        self._clear_active_quotation()

    def _dismiss_active_quotation(self) -> None:
        self._clear_active_quotation(collapse_selection=True)

    def _add_code_to_active_quotation(self) -> None:
        view = self._active_document_quotation()
        if view is None:
            return
        shown = self._displayed_range(view)
        if shown is None:
            return
        self._select_quotation_text_range(shown)
        self._apply_active_selection_palette()
        self.code_selected_passage()

    # --- quotations and codes (handlers live in coding_controller.CodingController) ----------------------------------

    def create_quotation(self) -> None:
        self.coding.create_quotation()

    def create_quotation_and_code(self) -> None:
        self.coding.create_quotation_and_code()

    def _refresh_codings(self, document_id: DocumentId, quotation_id: QuotationId) -> None:
        self.coding._refresh_codings(document_id, quotation_id)

    # --- codebook (Stage 5.8) ----------------------------------------------------------------------------------------

    def new_code(self) -> None:
        """A new code at the root."""
        self._create_code(None)

    def _create_code(self, parent_id: CodeId | None) -> None:
        """A new code at the root, or under ``parent_id`` ("Nuevo subc\u00f3digo")."""
        if not self._may_start_change() or not self._project_open:
            return
        name = self._run_modal_prompt(lambda: self.prompts.code_name(self))
        if name is not None:
            self._submit(CreateCode(name, parent_id), lambda code_id: self._reload_codes(select=CodeId(str(code_id))))

    def new_subcode(self) -> None:
        parent = self.codes.current_node()
        if parent is None:
            self._show("refusal", messages.SELECTION["no_code"])
            return
        self._create_code(parent.code_id)  # the parent keeps its codings and its codability

    def edit_code(self) -> None:
        """Rename a code and set its description and colour: a global change, shown wherever the code appears."""
        if not self._may_start_change() or not self._project_open:
            return
        node = self.codes.current_node()
        if node is None:
            self._show("refusal", messages.SELECTION["no_code"])
            return
        answer = self._run_modal_prompt(lambda: self.prompts.edit_code(self, node.name, node.description, node.color))
        if answer is None:
            return
        name, description, color = answer
        self._submit(
            EditCode(node, name, description, color),
            lambda value: self._code_changed(value, messages.CODE_EDITED),
            self._code_change_failed,
        )

    def move_code(self) -> None:
        """Put the selected code (with its subcodes and codings) under another code, or at the root."""
        if not self._may_start_change() or not self._project_open:
            return
        node = self.codes.current_node()
        if node is None:
            self._show("refusal", messages.SELECTION["no_code"])
            return
        labels, targets, current = self.codes.parent_choices(node.code_id)
        index = self._run_modal_prompt(lambda: self.prompts.choose_parent(self, labels, current))
        if index is None or not 0 <= index < len(targets):
            return
        target = targets[index]
        self._submit(
            MoveCode(node, None if target is None else CodeId(target)),
            lambda value: self._code_changed(value, messages.CODE_MOVED),
            self._code_change_failed,
        )

    def _code_changed(self, value: object, text: str) -> None:
        assert isinstance(value, CodeChange)
        self._show("info", text if value.changed else messages.CODE_UNCHANGED)
        if value.changed:
            self._refresh_codebook()

    def _code_change_failed(self, error: ErrorInfo) -> None:
        self._show(
            "error" if error.category == "internal" else "refusal",
            messages.code_change_failed_text(error, error.reason),
        )
        self._refresh_codebook()  # show what is stored now; never retried

    def _refresh_codebook(self) -> None:
        """After a code change: the tree (keeping the selection; that reloads its coded quotations) and the code
        names shown on the displayed document's quotations."""
        self._reload_codes()
        binding = self._binding
        if binding is not None:
            quotation = self._selected_id(self.document_quotations)
            self._reload_quotations(binding.document_id, None if quotation is None else QuotationId(quotation))
        self._refresh_open_memo_links()

    def _reload_codes(self, select: CodeId | None = None) -> None:
        self._retrieval_shown = None  # Stage A9.4: a code-tree refresh may rename, move or remove the selected code
        self._update_actions()
        self._submit(LoadCodes(), lambda value: self._codes_loaded(value, select), self._codes_failed)

    def _codes_failed(self, error: ErrorInfo) -> None:
        """The hierarchy could not be loaded (for example it is damaged): no stale or partial tree stays on screen."""
        self.codes.clear_codes()
        self._code_selected(None, None)  # nothing selected: no coded results, counts or enabled code actions
        self._comparison_codes_failed()
        self._show(
            "error" if error.category == "internal" else "refusal", messages.code_tree_error_text(error, error.reason)
        )

    def _codes_loaded(self, value: object, select: CodeId | None) -> None:
        assert isinstance(value, tuple)
        current = select if select is not None else self.codes.current_code_id()
        for node in value:
            assert isinstance(node, CodeNode)
        self.codes.fill(value)
        if current is None or not self.codes.select_code(current):
            self._code_selected(None, None)  # nothing (or a vanished code) selected: no stale coded results
        self._comparison_codes_changed()
        self._sync_popover_for_selection()

    def _code_selected(self, current: QTreeWidgetItem | None, _previous: QTreeWidgetItem | None) -> None:
        self._clear_coded()  # also invalidates every retrieval request still on its way
        self._update_actions()
        if current is not None:
            self._reload_coded(CodeId(str(current.data(0, ID_ROLE))))

    def _reload_coded(self, code_id: CodeId) -> None:
        self._retrieval_shown = None  # Stage A9.4: the rows may stay, but they are not exportable until the reply
        self._update_actions()
        include = self.include_subcodes.isChecked()
        criteria = self._retrieval_filter  # immutable: the request keeps the criteria it was made for
        self._retrieval_seq += 1
        seq = self._retrieval_seq  # this request's identity
        self._retrieval_pending_seq = None
        if self._closing:
            return
        if self._retrieval_syncing and not criteria.is_empty:
            # the criteria are being reconciled with fresh options; the reconciliation asks once for the accepted ones
            self._set_retrieval_filter_state("pending")
            return
        if self._retrieval_filter_invalid:
            self._set_retrieval_filter_state("failed")
            return
        self._retrieval_pending_seq = seq
        if criteria.is_empty:  # no filter: the unfiltered retrieval, exactly as before the filter existed
            self._submit(
                LoadCodeRetrieval(code_id, include),
                lambda value: self._coded_loaded(code_id, include, seq, value),
                lambda error: self._retrieval_failed(code_id, include, seq, error),
            )
            return
        self._set_retrieval_filter_state("pending")
        options_seq = self._retrieval_options_seq
        self._submit(
            LoadFilteredCodeRetrieval(code_id, include, criteria),
            lambda value: self._filtered_loaded(code_id, include, criteria, seq, value),
            lambda error: self._filtered_failed(code_id, include, criteria, seq, options_seq, error),
        )

    def _retrieval_is_current(
        self, code_id: CodeId, include: bool, seq: int, criteria: RetrievalFilter = EMPTY_RETRIEVAL_FILTER
    ) -> bool:
        """A retrieval reply counts only if it answers the newest request of the panel (``seq``); the selected code,
        the toggle and the retrieval criteria must also still equal the request's (additional safeguards, not
        substitutes)."""
        return (
            seq == self._retrieval_seq
            and self.codes.current_code_id() == code_id
            and self.include_subcodes.isChecked() == include
            and self._retrieval_filter == criteria
        )

    def _clear_coded(self, *, keep_pending_retrieval: bool = False) -> None:
        if not keep_pending_retrieval:
            self._retrieval_seq += 1  # a reply to any earlier request must not repopulate the cleared panel
            self._retrieval_pending_seq = None
        self.coded_quotations.blockSignals(True)
        self.coded_quotations.clear()
        self.coded_quotations.blockSignals(False)
        self._coded = {}
        self._coded_matches = {}
        self._retrieval_display = None
        self._retrieval_shown = None  # Stage A9.4: nothing valid is shown until a reply is applied
        self.coded_counts.show_counts("")
        self._retrieval_unfiltered_failed = False
        state: RetrievalFilterState = "ready"
        if self._retrieval_syncing or keep_pending_retrieval:
            state = "pending"
        elif self._retrieval_filter_invalid:
            state = "failed"
        self._set_retrieval_filter_state(state)
        self._invalidate_context()  # the signals were blocked: there is no selection, so no context (Stage A9.3c2b2)

    def _coded_loaded(self, code_id: CodeId, include: bool, seq: int, value: object) -> bool:
        if not self._retrieval_is_current(code_id, include, seq):
            return False  # a newer request exists, or the selection or the toggle changed: this reply is obsolete
        assert isinstance(value, CodeRetrieval)
        self._fill_coded(value, include)
        self._retrieval_pending_seq = None
        self._retrieval_display = _RetrievalDisplay(seq)
        self._retrieval_shown = shown_retrieval(value, EMPTY_RETRIEVAL_FILTER, include)
        self.coded_counts.show_counts(
            messages.retrieval_counts_text(
                value.total_quotations,
                value.direct_quotations,
                value.subcode_only_quotations,
                value.matching_codings,
                include_subcodes=include,
                codable=value.is_codable,
            )
        )
        self._close_retrieval_details()  # what it showed is no longer what the panel shows
        self._update_actions()
        self._refresh_context()  # the list was filled with signals blocked: ask again, now that the state is committed
        return True

    def _fill_coded(self, value: CodeRetrieval, include: bool) -> None:
        """Replace the list of coded quotations with ``value``'s quotations (the counts are the caller's business)."""
        keep = self._selected_id(self.coded_quotations)
        self.coded_quotations.blockSignals(True)
        self.coded_quotations.clear()
        self._coded = {}
        self._coded_matches = {}
        for item in value.quotations:
            view = item.view
            self._coded[view.quotation_id] = view
            self._coded_matches[view.quotation_id] = item.matched
            name = self._document_names.get(view.document_id, "")
            text = f"{name} \u00b7 {_quotation_label(view)}"
            if include:
                matches = [(m.match is MatchKind.DIRECT, m.path) for m in item.matched]
                text += f"\n{messages.retrieval_match_text(matches)}"
            row = _item(text, view.quotation_id)
            color = self._quotation_color_for(view)
            row.setData(QUOTATION_COLOR_ROLE, color)
            row.setIcon(self._quotation_swatch(color, self.coded_quotations.palette()))
            row.setToolTip(text)
            self.coded_quotations.addItem(row)
            if view.quotation_id == keep:
                self.coded_quotations.setCurrentRow(self.coded_quotations.count() - 1)
        self.coded_quotations.blockSignals(False)

    def _retrieval_failed(self, code_id: CodeId, include: bool, seq: int, error: ErrorInfo) -> None:
        """A refused retrieval (for example a damaged hierarchy): no outdated or partial result stays on screen.
        An error of an obsolete request is discarded exactly like an obsolete success."""
        if not self._retrieval_is_current(code_id, include, seq):
            return
        self._clear_coded()
        self._retrieval_unfiltered_failed = True
        self._close_retrieval_details()
        self._update_actions()
        self._show(
            "error" if error.category == "internal" else "refusal", messages.retrieval_error_text(error, error.reason)
        )

    # --- the retrieval filter of "Citas codificadas" (Stage A9.2c1) -------------------------------------------------

    def _build_retrieval_heading(self, title: str) -> QWidget:
        """The heading of the coded quotations in one row: the title, the one-line filter summary and a small
        **Filtros** button with its menu. The row is exactly as tall as the title label alone was, and it asks for no
        width at all (its policy ignores the size hint, so neither the preferred nor the minimum width of the panel
        changes): the title and the summary share what is left and are elided when it is too little."""
        self.action_filter_retrieval = self._plain_action(messages.FILTER_QUOTATIONS, self.open_retrieval_filter_dialog)
        self.action_clear_retrieval_filter = self._plain_action(
            messages.CLEAR_QUOTATION_FILTERS, self.clear_retrieval_filter
        )
        self.action_retrieval_details = self._plain_action(messages.RETRIEVAL_DETAILS, self.show_retrieval_details)
        self.action_export_retrieval = self._plain_action(messages.EXPORT_RETRIEVAL, self.export_shown_retrieval)
        self.retrieval_filter_summary = _AbridgedLabel("")
        self.retrieval_filter_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.retrieval_filter_summary.setObjectName("retrievalFilterSummary")
        self.retrieval_filter_button = QToolButton()
        self.retrieval_filter_button.setObjectName("retrievalFilterButton")
        self.retrieval_filter_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.retrieval_filter_button.setText(messages.RETRIEVAL_FILTERS_BUTTON)
        self.retrieval_filter_button.setToolTip(messages.RETRIEVAL_FILTERS_BUTTON_HINT)
        self.retrieval_filter_button.setAccessibleName(messages.RETRIEVAL_FILTERS_ACCESSIBLE)
        self.retrieval_filter_button.setAccessibleDescription(messages.RETRIEVAL_FILTERS_BUTTON_HINT)
        self.retrieval_filter_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.retrieval_filter_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.retrieval_filter_button.setAutoRaise(True)
        menu = QMenu(self.retrieval_filter_button)
        menu.addAction(self.action_filter_retrieval)
        menu.addAction(self.action_clear_retrieval_filter)
        menu.addAction(self.action_retrieval_details)
        menu.addAction(self.action_export_retrieval)
        self.retrieval_filter_button.setMenu(menu)
        heading = _AbridgedLabel(title, natural=True)  # wants its text's width (rounded up) but can shrink
        heading.setBuddy(self.coded_quotations)
        heading.set_auto_height(False)
        self.retrieval_filter_summary.set_auto_height(False)
        self._retrieval_heading_title = title
        self._retrieval_heading_label = heading
        self._sync_retrieval_heading_height()
        container = QWidget()
        container.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(heading)
        row.addWidget(self.retrieval_filter_summary, 1)
        row.addWidget(self.retrieval_filter_button)
        return container

    def _reset_retrieval_filter(self) -> None:
        """No criteria and no options; every options reply still on its way becomes obsolete (the retrieval requests are
        invalidated by the caller's own clearing of the panel)."""
        self._retrieval_filter = EMPTY_RETRIEVAL_FILTER
        self._retrieval_filter_state = "ready"
        self._retrieval_filter_invalid = False
        self._retrieval_options_seq += 1
        self._retrieval_stale = False
        self._retrieval_syncing = False
        self._retrieval_dialog_wanted = False
        self._retrieval_dialog_open = False
        self._retrieval_dialog_invoker = None
        self._retrieval_options = None
        self._retrieval_names = {}
        self._retrieval_unfiltered_failed = False
        self._retrieval_pending_seq = None
        self._retrieval_display = None
        self._retrieval_shown = None
        self._update_retrieval_summary()

    def _set_retrieval_filter_state(self, state: RetrievalFilterState) -> None:
        self._retrieval_filter_state = state
        self._update_retrieval_summary()

    def _update_retrieval_summary(self) -> None:
        self._close_retrieval_details()  # the state or the criteria changed: open details would describe the old ones
        label = self.retrieval_filter_summary
        previous_tooltip = label.toolTip()
        criteria = self._retrieval_filter
        if not self._project_open or criteria.is_empty:
            label.set_abridged("", "", "")
            label.setAccessibleDescription("")
        else:
            counts = (len(criteria.document_ids), len(criteria.documents.group_ids), len(criteria.documents.conditions))
            state = self._retrieval_filter_state
            preview, lines = self._retrieval_criteria_presentation()
            short = messages.retrieval_filter_summary_abridged(state, *counts)
            text = messages.retrieval_filter_summary_text(state, *counts)
            count_sentence = messages.retrieval_filter_summary_tooltip(state, *counts)
            label.set_abridged(f"{short}: {preview}" if state == "ready" and preview else text, short, count_sentence)
            description = ""
            if lines:
                description = count_sentence + "\n" + " y\n".join(lines)
                tooltip = (
                    f"<pre>{html.escape(description)}</pre>"
                    if "<" in description or "&" in description
                    else description
                )
                label.setToolTip(tooltip)
                if any(condition.values for condition in criteria.documents.conditions):
                    _, exact_lines = self._retrieval_criteria_presentation(include_value_identity=True)
                    description = count_sentence + "\n" + " y\n".join(exact_lines)
            label.setAccessibleDescription(description)
        if previous_tooltip != label.toolTip() and QToolTip.isVisible() and QToolTip.text() == previous_tooltip:
            # Qt delays hideText(). Replace the obsolete text immediately, then let Qt dismiss the popup.
            QToolTip.showText(QCursor.pos(), label.toolTip() or messages.RETRIEVAL_DETAILS_UNFILTERED, label)
            QToolTip.hideText()

    # --- keyboard-accessible details of the retrieval (Stage A9.2f) -------------------------------------------------

    def show_retrieval_details(self) -> None:
        """Show the whole summary, the criteria and the counts as read-only text. Nothing is asked of the worker: this
        is what the window already holds. Focus goes back to the control that had it (the filter button or the list)."""
        if self._closing or not self._project_open or self._retrieval_details_showing:
            return
        invoker = QApplication.focusWidget()
        self._retrieval_details_showing = True
        try:
            self.prompts.show_retrieval_details(self, messages.RETRIEVAL_DETAILS_TITLE, self._retrieval_details_text())
        finally:
            self._retrieval_details_showing = False
        if invoker is not None and not self._closing:
            with contextlib.suppress(RuntimeError):  # the control was deleted meanwhile: nothing to give focus to
                invoker.setFocus(Qt.FocusReason.OtherFocusReason)

    def _close_retrieval_details(self) -> None:
        """The retrieval changed: details that are open describe what is no longer there, so they close."""
        if not self._retrieval_details_showing:
            return
        for dialog in self.findChildren(_RetrievalDetailsDialog):
            dialog.reject()

    def _retrieval_details_text(self) -> str:
        criteria = self._retrieval_filter
        state = self._retrieval_filter_state
        counts = self.coded_counts.text()
        summary = ""
        lines: list[str] = []
        if not criteria.is_empty:
            summary = messages.retrieval_filter_summary_tooltip(
                state, len(criteria.document_ids), len(criteria.documents.group_ids), len(criteria.documents.conditions)
            )
            _, lines = self._retrieval_criteria_presentation(include_ids=True, include_value_identity=True)
        if not criteria.is_empty and state == "pending":
            outcome = "updating"
        elif not criteria.is_empty and state == "failed":
            outcome = "failed"
        elif state == "unavailable":
            outcome = "unavailable"
        elif self.codes.current_code_id() is None:
            outcome = "no_code"
        elif counts:
            outcome = "counts"
        elif self._retrieval_unfiltered_failed:
            outcome = "failed"
        else:
            outcome = "loading"
        return messages.retrieval_details_text(summary=summary, criteria=lines, outcome=outcome, counts=counts)

    def _retrieval_criteria_match_options(self, options: RetrievalFilterOptions) -> bool:
        """Check the complete reference catalogs and canonical types, regardless of value occurrence."""
        criteria = self._retrieval_filter
        if (
            criteria.restricted_to(options.document_ids, options.filters.group_ids, options.filters.attribute_ids)
            != criteria
        ):
            return False
        try:
            check_retrieval_values(criteria, {a.attribute_id: a.value_type for a in options.filters.attributes})
        except ValidationError:
            return False
        return True

    def _retrieval_criteria_presentation(
        self, *, include_ids: bool = False, include_value_identity: bool = False
    ) -> tuple[str, list[str]]:
        """Describe verified references. The details include stable IDs even for undetected look-alikes."""
        criteria = self._retrieval_filter
        options = self._retrieval_options
        if self._retrieval_filter_state not in ("ready", "unavailable") or self._retrieval_stale or options is None:
            return "", []
        if not self._retrieval_criteria_match_options(options):
            return "", []
        documents: list[str] = []
        if criteria.document_ids:
            look_alike, prefixes = retrieval_document_disambiguation(options.documents)
            selected = (d for d in options.documents if d.document_id in criteria.document_ids)
            for document in sorted_by_name(selected, lambda d: d.name, lambda d: d.document_id):
                name = document.name
                prefix = prefixes.get(name, 0)
                identifier = document.document_id if include_ids else document.document_id[:prefix]
                documents.append(messages.retrieval_text_choice(name, name in look_alike, identifier=identifier))

        groups: list[str] = []
        if criteria.documents.group_ids:
            look_alike = ambiguous_values(g.name for g in options.filters.groups)
            selected_groups = (g for g in options.filters.groups if g.group_id in criteria.documents.group_ids)
            groups = [
                messages.retrieval_text_choice(
                    g.name, g.name in look_alike, identifier=g.group_id if include_ids else ""
                )
                for g in sorted_by_name(selected_groups, lambda g: g.name, lambda g: g.group_id)
            ]

        conditions: list[tuple[str, list[str], bool]] = []
        if criteria.documents.conditions:
            attributes = {a.attribute_id: a for a in options.filters.attributes}
            by_id = {c.attribute_id: c for c in criteria.documents.conditions}
            look_alike = ambiguous_values(a.name for a in attributes.values())
            selected_attributes = (attributes[key] for key in by_id)
            for attr in sorted_by_name(selected_attributes, lambda a: a.name, lambda a: a.attribute_id):
                condition = by_id[attr.attribute_id]
                if attr.value_type == "text":
                    ordered = sorted_by_name(condition.values, lambda v: v, lambda _: "")
                    if include_value_identity:
                        values = [
                            f"{messages.retrieval_text_choice(value, False)} {messages.retrieval_value_identity(value)}"
                            for value in ordered
                        ]
                    else:
                        catalog = {choice.value for choice in attr.values} | condition.values
                        flagged = ambiguous_values(catalog, lambda v: messages.attribute_value_display("text", v))
                        values = [messages.retrieval_text_choice(value, value in flagged) for value in ordered]
                else:
                    values = [messages.attribute_value_display(attr.value_type, v) for v in sorted(condition.values)]
                conditions.append(
                    (
                        messages.retrieval_text_choice(
                            attr.name, attr.name in look_alike, identifier=attr.attribute_id if include_ids else ""
                        ),
                        values,
                        condition.include_missing,
                    )
                )
        return messages.named_retrieval_criteria(documents, groups, conditions)

    def open_retrieval_filter_dialog(self) -> None:
        """Ask for the options as they are stored now, then let the person choose. A read: allowed while a change is
        pending. Only the newest options reply opens the dialog."""
        if self._closing or not self._project_open or self._retrieval_dialog_open:
            return
        self._retrieval_dialog_invoker = QApplication.focusWidget() or self.focusWidget()
        self._retrieval_dialog_wanted = True  # survives a refresh that overtakes this options request
        self._request_retrieval_options()

    def _request_retrieval_options(self) -> None:
        self._retrieval_options_seq += 1
        seq = self._retrieval_options_seq  # this request's identity
        generation = self._generation  # the project it was asked for
        retrieval_cutoff = self._retrieval_seq  # the worker executes requests in submission order
        self._submit(
            LoadRetrievalFilterOptions(),
            lambda value: self._retrieval_options_loaded(seq, generation, retrieval_cutoff, value),
            lambda error: self._retrieval_options_failed(seq, generation, error),
        )

    def _retrieval_options_current(self, seq: int, generation: int) -> bool:
        return (
            seq == self._retrieval_options_seq
            and generation == self._generation
            and not self._closing
            and self._project_open
        )

    def _retrieval_options_loaded(self, seq: int, generation: int, retrieval_cutoff: int, value: object) -> bool:
        if not self._retrieval_options_current(seq, generation):
            return False  # a newer request exists, or the project is gone or another one: nothing for this reply
        assert isinstance(value, RetrievalFilterOptions)
        self._retrieval_options = value
        if self._retrieval_stale:  # something changed after the criteria were last checked: reconcile, ask once
            self._reconcile_retrieval_filter(value)
        elif not self._retrieval_filter.is_empty:
            self._check_retrieval_against_options(value, retrieval_cutoff)
        self._remember_retrieval_names(value)
        if self._retrieval_dialog_wanted:
            self._retrieval_dialog_wanted = False
            invoker, self._retrieval_dialog_invoker = self._retrieval_dialog_invoker, None
            self._choose_retrieval_filter(value, invoker)
        return True

    def _check_retrieval_against_options(self, options: RetrievalFilterOptions, cutoff: int) -> None:
        """Apply catalog proof to earlier reads in the worker queue, regardless of callback delivery order."""
        display = self._retrieval_display
        pending = self._retrieval_pending_seq
        covers_display = display is not None and display.seq <= cutoff
        covers_pending = pending is not None and pending <= cutoff
        covers_current = (display is None or covers_display) and (pending is None or covers_pending)
        invalid = not self._retrieval_criteria_match_options(options)
        if covers_current:
            self._retrieval_filter_invalid = invalid

        zero_scope = not invalid and options.filters.rules_out_documents(self._retrieval_filter.documents)
        positive_scope = display is not None and (display.documents_in_scope or 0) > 0
        retire_display = covers_display and (invalid or (zero_scope and positive_scope))
        supersede_pending = covers_pending and (invalid or zero_scope)
        if retire_display or supersede_pending or (covers_current and invalid):
            keep_pending = pending is not None and not supersede_pending
            self._clear_coded(keep_pending_retrieval=keep_pending)
            if zero_scope and not keep_pending:
                self._set_retrieval_filter_state("unavailable")
            self._update_actions()
        else:
            self._update_retrieval_summary()

    def _choose_retrieval_filter(self, options: RetrievalFilterOptions, invoker: QWidget | None = None) -> None:
        """Show the dialog (modal) for these options and the criteria of now. A change that succeeds while it is open
        is dealt with when it closes: cancelled, the current criteria are reconciled; accepted, the accepted criteria
        are. Nothing is applied behind the dialog."""
        generation = self._generation
        self._retrieval_dialog_open = True
        try:
            chosen = self._run_modal_prompt(
                lambda: self.prompts.choose_retrieval_filter(self, options, self._retrieval_filter),
                invoker=invoker,
            )
        finally:
            self._retrieval_dialog_open = False
        if self._closing or not self._project_open or generation != self._generation:
            return  # the project changed while the dialog was open
        if chosen is None:  # cancelled (nothing changes by itself)
            if self._retrieval_stale:
                self._begin_retrieval_sync()
            return
        if (self._retrieval_stale or self._retrieval_options is not options) and not chosen.is_empty:
            self._retrieval_filter = chosen  # what was accepted is reconciled with fresh options before it is asked
            self._begin_retrieval_sync()
        elif chosen != self._retrieval_filter or self._retrieval_filter_state in (
            "failed",
            "unavailable",
        ):  # the same again retries
            self._apply_retrieval_filter(chosen)

    def _retrieval_options_failed(self, seq: int, generation: int, error: ErrorInfo) -> bool:
        if not self._retrieval_options_current(seq, generation):
            return False
        self._retrieval_dialog_wanted = False
        self._retrieval_dialog_invoker = None
        if not self._retrieval_syncing:
            self._show_error(error)  # the criteria stay as they were
            return True
        # the refresh a metadata change needed did not happen: this is no proof that anything was deleted, so nothing
        # is pruned and nothing is asked; the criteria stay for correction and the filter shows as failed
        self._retrieval_syncing = False
        self._set_retrieval_filter_state("failed")
        self._update_actions()
        self._show(
            "error" if error.category == "internal" else "refusal",
            messages.retrieval_filter_refresh_error_text(error),
        )
        return True

    # --- keeping the retrieval filter in step with metadata changes (Stage A9.2c2) ----------------------------------

    def _retrieval_inputs_changed(self) -> None:
        """A successful change to documents, groups, memberships, attributes or values: with an active retrieval filter
        the shown results are no longer authoritative. With no active filter, an outstanding first chooser gets fresh
        options. An open first chooser refreshes only if its stale selection is applied. Called by success handlers."""
        self._retrieval_options = None
        self._search_inputs_changed()
        self._comparison_inputs_changed()
        if not self._project_open or self._closing:
            return
        if self._retrieval_filter.is_empty:
            if self._retrieval_dialog_wanted:
                self._request_retrieval_options()
            return
        self._begin_retrieval_sync()

    def _begin_retrieval_sync(self) -> None:
        """Invalidate what the panel shows or awaits (the sequence advances), hold the panel back and ask for the
        options again (unless the dialog is open: it is dealt with once it closes)."""
        if self._retrieval_filter.is_empty:
            self._retrieval_stale = self._retrieval_syncing = False
            return
        self._retrieval_stale = True
        self._retrieval_syncing = True
        self._clear_coded()  # a retrieval reply still on its way is obsolete from here on
        self._set_retrieval_filter_state("pending")
        self._update_actions()
        if not self._retrieval_dialog_open:
            self._request_retrieval_options()

    def _reconcile_retrieval_filter(self, options: RetrievalFilterOptions) -> None:
        """Remove, explicitly, the documents, groups and attribute conditions that these (fresh, complete) options do
        not know, then ask for the retrieval once for the criteria that result."""
        before = self._retrieval_filter
        after = before.restricted_to(options.document_ids, options.filters.group_ids, options.filters.attribute_ids)
        if after != before:
            self._announce_removed_retrieval_references(before, after)
        self._apply_retrieval_filter(after)

    def _remember_retrieval_names(self, options: RetrievalFilterOptions) -> None:
        for document in options.documents:
            self._retrieval_names[document.document_id] = document.name
        for group in options.filters.groups:
            self._retrieval_names[group.group_id] = group.name
        for attribute in options.filters.attributes:
            self._retrieval_names[attribute.attribute_id] = attribute.name

    def _announce_removed_retrieval_references(self, before: RetrievalFilter, after: RetrievalFilter) -> None:
        names = self._retrieval_names
        removed: list[str] = []
        for document_id in sorted(before.document_ids - after.document_ids):
            name = names.get(document_id)
            removed.append(f"el documento \u00ab{name}\u00bb" if name is not None else "un documento")
        for group_id in sorted(before.documents.group_ids - after.documents.group_ids):
            name = names.get(group_id)
            removed.append(f"el grupo \u00ab{name}\u00bb" if name is not None else "un grupo")
        for attribute_id in sorted(set(before.documents.attribute_ids) - set(after.documents.attribute_ids)):
            name = names.get(attribute_id)
            removed.append(f"el atributo \u00ab{name}\u00bb" if name is not None else "un atributo")
        current = self.banner.text() if self.banner_kind in ("info", "none") else ""
        text = messages.retrieval_filter_removed_text(removed, emptied=after.is_empty)
        self._show("info", f"{current} {text}".strip())

    def clear_retrieval_filter(self) -> None:
        """Remove every criterion: the unfiltered retrieval of the selected code is shown again."""
        if self._closing or not self._project_open or self._retrieval_filter.is_empty:
            return
        self._apply_retrieval_filter(EMPTY_RETRIEVAL_FILTER)

    def _apply_retrieval_filter(self, criteria: RetrievalFilter) -> None:
        """Set the criteria (session state), drop what the panel shows and ask again for the selected code. Anything
        still on its way for the old criteria is obsolete (``_clear_coded`` advances the sequence)."""
        self._retrieval_filter_invalid = self._retrieval_filter_invalid and criteria == self._retrieval_filter
        self._retrieval_filter = criteria
        code = self.codes.current_code_id()
        if code is None and self._retrieval_options is not None:
            self._retrieval_filter_invalid = not self._retrieval_criteria_match_options(self._retrieval_options)
        self._retrieval_stale = False  # these criteria are decided; nothing is held back any more
        self._retrieval_syncing = False
        self._clear_coded()
        self._update_actions()
        if code is not None and self._project_open and not self._closing:
            self._reload_coded(CodeId(code))

    def _filtered_loaded(
        self, code_id: CodeId, include: bool, criteria: RetrievalFilter, seq: int, value: object
    ) -> bool:
        if not self._retrieval_is_current(code_id, include, seq, criteria):
            return False  # a newer request exists, or the code, the toggle or the criteria changed: obsolete
        assert isinstance(value, FilteredRetrieval)
        retrieval = value.retrieval
        if value.criteria != criteria or retrieval.code_id != code_id or retrieval.include_subcodes != include:
            self._clear_coded()  # a reply that does not say what was asked: never shown, never turned into another one
            self._set_retrieval_filter_state("failed")
            self._update_actions()
            self._show("error", messages.RETRIEVAL_FILTER_MISMATCH)
            return True
        self._fill_coded(retrieval, include)
        self._retrieval_pending_seq = None
        self._retrieval_display = _RetrievalDisplay(seq, value.documents_in_scope)
        self._retrieval_shown = shown_retrieval(value, criteria, include)
        self.coded_counts.show_counts(  # the whole detail is the text, tooltip and accessible name; one line is painted
            messages.filtered_retrieval_counts_text(
                retrieval.total_quotations,
                value.unfiltered_total_quotations,
                retrieval.direct_quotations,
                retrieval.subcode_only_quotations,
                retrieval.matching_codings,
                value.documents_in_scope,
                value.documents_total,
                include_subcodes=include,
                codable=retrieval.is_codable,
            ),
            messages.filtered_retrieval_counts_abridged(
                retrieval.total_quotations,
                value.unfiltered_total_quotations,
                value.documents_in_scope,
                value.documents_total,
                codable=retrieval.is_codable,
            ),
        )
        self._set_retrieval_filter_state("ready")
        self._update_actions()
        self._refresh_context()  # see ``_coded_loaded``
        return True

    def _filtered_failed(
        self, code_id: CodeId, include: bool, criteria: RetrievalFilter, seq: int, options_seq: int, error: ErrorInfo
    ) -> bool:
        """A refused or failed filtered retrieval (a document, group or attribute that is gone, a damaged hierarchy...):
        the list is cleared and the filter stays shown as active with an error; unfiltered results are never shown in
        its place. An error of an obsolete request is discarded exactly like an obsolete success."""
        if not self._retrieval_is_current(code_id, include, seq, criteria):
            return False
        if error.code == "REFERENCE_NOT_FOUND":
            # The current read contradicted earlier options. Keep criteria for correction and discard older options.
            self._retrieval_options = None
            if error.reason == "unknown" and not error.integrity:  # filter references, rather than an unknown code
                self._retrieval_filter_invalid = True
            if self._retrieval_options_seq == options_seq:
                self._retrieval_options_seq += 1
                if self._retrieval_dialog_wanted:
                    self._request_retrieval_options()  # fulfill the explicit chooser request with current options
        self._clear_coded()
        self._set_retrieval_filter_state("failed")
        self._update_actions()
        self._show(
            "error" if error.category == "internal" else "refusal",
            messages.filtered_retrieval_error_text(error, error.reason),
        )
        return True

    def _include_subcodes_toggled(self, _checked: bool) -> None:
        self._clear_coded()  # results of the other setting must not stay on screen while the new ones are loading
        self._update_actions()
        code = self.codes.current_code_id()
        if code is not None and self._project_open and not self._closing:
            self._reload_coded(CodeId(code))

    # --- document groups (Stage A7.3) -----------------------------------------------------------------------------

    def _selected_group(self) -> DocumentGroupView | None:
        group_id = self._selected_id(self.groups)
        return next((g for g in self._groups if g.group_id == group_id), None)

    def _reload_groups(self, select: DocumentGroupId | None = None) -> None:
        """Ask for the groups again. Only the newest request of the panel may change it (strict latest wins)."""
        self._groups_seq += 1
        seq = self._groups_seq  # this request's identity
        keep = select if select is not None else self._selected_id(self.groups)
        self._submit(
            LoadGroups(),
            lambda value: self._groups_loaded(seq, keep, value),
            lambda error: self._groups_failed(seq, error),
        )
        self._filter_inputs_changed()  # memberships, names or the groups themselves changed

    def _groups_loaded(self, seq: int, keep: str | None, value: object) -> bool:
        if seq != self._groups_seq:
            return False  # a newer request exists (or the panel was cleared): this reply is obsolete
        assert isinstance(value, tuple)
        self._groups = value
        self._fill_groups(keep)
        return True

    def _groups_failed(self, seq: int, error: ErrorInfo) -> None:
        """A failed load: no outdated list stays on screen. An error of an obsolete request is discarded."""
        if seq != self._groups_seq:
            return
        self._clear_groups()
        self._show_error(error)

    def _clear_groups(self) -> None:
        self._groups_seq += 1  # a reply to any earlier request must not repopulate the cleared panel
        self._groups = ()
        self.groups.blockSignals(True)
        self.groups.clear()
        self.groups.blockSignals(False)
        self._group_selected()

    def _fill_groups(self, keep: str | None) -> None:
        collator = QCollator(QLocale("es"))

        def by_name(a: DocumentGroupView, b: DocumentGroupView) -> int:
            """Spanish collation, then exact code points, then id (deterministic for equal-looking names)."""
            return (
                collator.compare(a.name, b.name)
                or (a.name > b.name) - (a.name < b.name)
                or (a.group_id > b.group_id) - (a.group_id < b.group_id)
            )

        ordered = sorted(self._groups, key=cmp_to_key(by_name))
        self.groups.blockSignals(True)
        self.groups.clear()
        for group in ordered:
            row = _item(messages.group_label(group.name, group.member_count), group.group_id)
            row.setToolTip(group.description or group.name)
            self.groups.addItem(row)
            if group.group_id == keep:
                self.groups.setCurrentRow(self.groups.count() - 1)
        self.groups.blockSignals(False)
        self._group_selected()

    def _group_selected(self, *_args: object) -> None:
        """Show the members of the selected group from the loaded groups (no request: a selection never reads)."""
        group = self._selected_group()
        self.group_members.blockSignals(True)
        self.group_members.clear()
        if group is not None:
            for member in group.members:
                self.group_members.addItem(_item(member.name, member.document_id))
        self.group_members.blockSignals(False)
        if not self._groups:
            self.group_hint.setText(messages.NO_GROUPS)
        elif group is None:
            self.group_hint.setText(messages.NO_GROUP_SELECTED)
        elif not group.members:
            self.group_hint.setText(messages.NO_MEMBERS)
        else:
            self.group_hint.setText("")
        self._update_actions()

    def _need_group(self) -> DocumentGroupView | None:
        group = self._selected_group()
        if group is None:
            self._show("refusal", messages.SELECT_GROUP_FIRST)
        return group

    def new_group(self) -> None:
        if not self._may_start_change() or not self._project_open:
            return
        answer = self._run_modal_prompt(lambda: self.prompts.group_form(self, messages.GROUP_FORM_NEW, "", ""))
        if answer is not None:
            self._submit(CreateGroup(*answer), self._group_created, self._group_failed)

    def _group_created(self, value: object) -> None:
        assert isinstance(value, str)
        self._show("info", messages.GROUP_CREATED)
        self._reload_groups(select=DocumentGroupId(value))
        self._retrieval_inputs_changed()

    def edit_group(self) -> None:
        if not self._may_start_change() or not self._project_open:
            return
        group = self._need_group()
        if group is None:
            return
        answer = self._run_modal_prompt(
            lambda: self.prompts.group_form(self, messages.GROUP_FORM_EDIT, group.name, group.description)
        )
        if answer is None:
            return
        if answer == (group.name, group.description):
            self._show("info", messages.GROUP_UNCHANGED)
            return
        self._submit(EditGroup(group, *answer), self._group_edited, self._group_failed)

    def _group_edited(self, value: object) -> None:
        assert isinstance(value, GroupChange)
        self._show("info", messages.GROUP_EDITED if value.changed else messages.GROUP_UNCHANGED)
        self._reload_groups(select=value.group_id)
        if value.changed:
            self._retrieval_inputs_changed()

    def edit_group_members(self) -> None:
        if not self._may_start_change() or not self._project_open:
            return
        group = self._need_group()
        if group is None:
            return
        invoker = QApplication.focusWidget() or self.focusWidget()
        ids = list(self._document_names)  # the documents in listing order
        labels = tuple(self._document_names[document_id] for document_id in ids)
        current = set(group.member_ids)
        answer = self._run_modal_prompt(
            lambda: self.prompts.choose_group_members(
                self, group.name, labels, frozenset(i for i, document_id in enumerate(ids) if document_id in current)
            ),
            invoker=invoker,
        )
        if answer is None:
            return
        # a member that is not in the loaded document list (it cannot be shown) is kept, never dropped silently
        wanted = {ids[i] for i in answer if 0 <= i < len(ids)} | (current - set(ids))
        if wanted == current:
            self._show("info", messages.GROUP_UNCHANGED)
            return
        removed = len(current - wanted)
        if removed and not self._run_modal_prompt(
            lambda: self.prompts.confirm_group_action(
                self,
                messages.GROUP_MEMBERS_TITLE,
                messages.group_removal_confirmation(group.name, removed),
                messages.GROUP_REMOVE_ACCEPT,
            ),
            invoker=invoker,
        ):
            return
        members = tuple(DocumentId(document_id) for document_id in ids if document_id in wanted)
        self._submit(
            SetGroupMembers(group.group_id, group.member_ids, members), self._members_changed, self._group_failed
        )

    def _members_changed(self, value: object) -> None:
        assert isinstance(value, MembershipChange)
        text = messages.group_members_changed_text(value.added, value.removed)
        self._show("info", text if value.added or value.removed else messages.GROUP_UNCHANGED)
        self._reload_groups(select=value.group_id)
        if value.added or value.removed:
            self._retrieval_inputs_changed()

    def delete_group(self) -> None:
        if not self._may_start_change() or not self._project_open:
            return
        group = self._need_group()
        if group is None:
            return
        if not self._run_modal_prompt(
            lambda: self.prompts.confirm_group_action(
                self,
                messages.DELETE_GROUP.rstrip("\u2026"),
                messages.group_delete_confirmation(group.name, group.member_count),
                messages.GROUP_DELETE_ACCEPT,
            )
        ):
            return
        self._submit(DeleteGroup(group), self._group_deleted, self._group_failed)

    def _group_deleted(self, value: object) -> None:
        assert isinstance(value, GroupDeletion)
        self._show("info", messages.group_deleted_text(value.removed_memberships))
        self._reload_groups()
        self._retrieval_inputs_changed()

    def _group_failed(self, error: ErrorInfo) -> None:
        """A refused or failed group command: say why. A stale view or a vanished group also refreshes the list, so
        the next attempt starts from what is stored."""
        self._show(
            "error" if error.category == "internal" else "refusal", messages.group_error_text(error, error.reason)
        )
        if self._project_open and not self._closing and error.code == "REFERENCE_NOT_FOUND":
            self._reload_groups()

    def open_group_document(self) -> None:
        """Show the selected member's document in the document view (the same as choosing it in the document list)."""
        document_id = self._selected_id(self.group_members)
        if document_id is None:
            self._show("refusal", messages.SELECT_MEMBER_FIRST)
            return
        for row in range(self.documents.count()):
            if self.documents.item(row).data(ID_ROLE) == document_id:
                self.show_document_tab()
                self.documents.setCurrentRow(row)
                return
        self._show("refusal", messages.DOCUMENT_NOT_LISTED)

    # --- typed document attributes (Stage A7.4) ----------------------------------------------------------------------

    @staticmethod
    def _fixed_hint(label: QLabel) -> None:
        """A one-line hint of constant size and always visible: its text changes with every document selection, and a
        label that wraps, or appears and disappears, makes the window lay out again while a document is being shown."""
        label.setWordWrap(False)
        label.setFixedHeight(label.fontMetrics().height() + 4)
        label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    @staticmethod
    def _attribute_table(headers: tuple[str, str, str], name: str) -> QTableWidget:
        """A read-only, single-selection table whose long names and values wrap instead of being cut off."""
        table = QTableWidget(0, 3)
        table.setObjectName(name)
        table.setHorizontalHeaderLabels(list(headers))
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setTabKeyNavigation(False)
        table.setWordWrap(True)
        table.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)  # content never sizes the window
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        header = table.horizontalHeader()
        is_values = name == "documentAttributes"
        resize = QHeaderView.ResizeMode
        header.setSectionResizeMode(0, resize.Interactive if is_values else resize.Stretch)
        header.setSectionResizeMode(1, resize.ResizeToContents)
        header.setSectionResizeMode(2, resize.Stretch if is_values else resize.ResizeToContents)
        if is_values:
            table.setColumnWidth(0, scaled_px(table.fontMetrics(), 250))
        return table

    def _plain_action(self, label: str, slot: Callable[[], None]) -> QAction:
        action = QAction(label, self)
        action.triggered.connect(slot)
        return action

    @staticmethod
    def _button_row(name: str, actions: tuple[QAction, ...]) -> QWidget:
        """A row of text buttons, one per action. Not a ``QToolBar``: a tool bar nested in the window re-lays out the
        window's own tool bar areas whenever its actions are enabled or disabled (Stage A7.4)."""
        row = QWidget()
        row.setObjectName(name)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        for index, action in enumerate(actions):
            button = QToolButton()
            button.setObjectName(f"{name}Button_{index}")
            button.setDefaultAction(action)
            button.setAccessibleName(action.text().rstrip("\u2026"))
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            button.setAutoRaise(True)
            layout.addWidget(button)
        layout.addStretch(1)
        return row

    def _build_bottom_stack(self) -> QStackedWidget:
        """The bottom slot of the vertical splitter: page 0 is the attribute panel (the default, unchanged), page 1 the
        quotation context preview (Stage A9.3c2b1, layout only). The stack takes the attribute panel's place in the
        splitter, so the splitter, its sizes and its minimum are those of the panel (the preview's own minimum is
        smaller). The preview starts in its empty state. Stage A9.3c2b2 connects it: "Ir a la cita" and "Volver a
        atributos" (also Escape, scoped to the preview and its children) are handled by the window, which also owns the
        context requests (``view_quotation_context`` and the section below). Showing a page asks for nothing."""
        stack = QStackedWidget()
        stack.setObjectName("bottomStack")
        stack.addWidget(self._build_attribute_panel())
        self.context_preview = ContextPreview()
        stack.addWidget(self.context_preview)
        stack.setCurrentWidget(self.attribute_panel)
        self.context_preview.back_to_attributes_requested.connect(self._leave_context_page)
        self.context_preview.go_to_quotation_requested.connect(self._go_to_context_quotation)
        self.context_preview.expand_requested.connect(self.expand_context)
        escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self.context_preview)
        escape.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)  # only while the focus is in the preview
        escape.activated.connect(self._escape_in_preview)
        self._context_escape = escape
        self.bottom_stack = stack
        return stack

    def _show_attributes_page(self) -> None:
        """Show the attribute panel (the default page). No selection, document or project data changes; whatever the
        context page asked for is invalidated (its replies are ignored from here on)."""
        self._context_origin = None
        self._invalidate_context()
        self._show_bottom_page(self.attribute_panel, self.attributes)

    def _show_context_page(self) -> None:
        """Show the context preview as it is: no request is made by switching pages (``view_quotation_context`` does
        that)."""
        self._show_bottom_page(self.context_preview, self.context_preview.back_button)

    def _show_bottom_page(self, page: QWidget, focus_target: QWidget) -> None:
        """Make ``page`` the visible one. When the keyboard focus sits on the page being hidden it moves to
        ``focus_target`` (a control of the page now shown) instead of being left to Qt's search for a next widget."""
        shown = self.bottom_stack.currentWidget()
        if shown is page:
            return
        focused = QApplication.focusWidget()
        moves_focus = shown is not None and focused is not None and shown.isAncestorOf(focused)
        self.bottom_stack.setCurrentWidget(page)
        if moves_focus:
            focus_target.setFocus(Qt.FocusReason.OtherFocusReason)

    def _build_attribute_panel(self) -> QWidget:
        """The bottom panel: the project's attribute definitions (left) and the selected document's attributes (right),
        each with its own buttons, so no toolbar row overflows and the existing panes keep their place. It is part of
        the central layout (a vertical splitter the person can drag), not a dock: a dock re-sizes the window."""
        self.action_new_attribute = self._plain_action(messages.NEW_ATTRIBUTE, self.new_attribute)
        self.action_edit_attribute = self._plain_action(messages.EDIT_ATTRIBUTE, self.edit_attribute)
        self.action_delete_attribute = self._plain_action(messages.DELETE_ATTRIBUTE, self.delete_attribute)
        self.action_edit_document_attributes = self._plain_action(
            messages.EDIT_DOCUMENT_ATTRIBUTES, self.edit_document_attributes
        )
        definitions_bar = self._button_row(
            "attributeActions", (self.action_new_attribute, self.action_edit_attribute, self.action_delete_attribute)
        )
        values_bar = self._button_row("documentAttributeActions", (self.action_edit_document_attributes,))
        content = QWidget()
        columns = QHBoxLayout(content)
        columns.setContentsMargins(6, 2, 6, 2)
        for hint, table, bar in (
            (self.attribute_hint, self.attributes, definitions_bar),
            (self.doc_attribute_hint, self.doc_attribute_table, values_bar),
        ):
            column = QVBoxLayout()
            column.setSpacing(2)
            column.addWidget(hint)  # the column's title, followed by what to do when there is nothing to show
            column.addWidget(table)
            column.addWidget(bar)
            columns.addLayout(column, 1)
        content.setObjectName("attributePanel")
        content.setMinimumHeight(110)
        self.attribute_panel = content
        self._show_attribute_hints()
        return content

    def _selected_attribute(self) -> AttributeDefinition | None:
        row = self.attributes.currentRow()
        item = self.attributes.item(row, 0) if row >= 0 else None
        if item is None:
            return None
        attribute_id = item.data(ID_ROLE)
        return next((a for a in self._attributes if a.attribute_id == attribute_id), None)

    def _selected_document_id(self) -> DocumentId | None:
        selected = self._selected_id(self.documents)
        return None if selected is None else DocumentId(selected)

    def _show_attribute_hints(self) -> None:
        """The empty states: no attributes, no document selected, a project that has no attribute to show."""
        definitions = "" if self._attributes or not self._project_open else messages.NO_ATTRIBUTES
        self.attribute_hint.setText(_titled(messages.ATTRIBUTES_TITLE, definitions))
        if not self._project_open or self._selected_document_id() is None:
            text = messages.NO_DOCUMENT_SELECTED
        elif self._doc_attrs is not None and not self._doc_attrs.rows:
            text = messages.NO_ATTRIBUTES
        else:
            text = ""
        self.doc_attribute_hint.setText(_titled(messages.DOCUMENT_ATTRIBUTES_TITLE, text))

    # -- the definitions panel

    def _reload_attributes(self, select: AttributeId | None = None) -> None:
        """Ask for the definitions again. Only the newest request of the panel may change it (strict latest wins)."""
        self._attributes_seq += 1
        seq = self._attributes_seq  # this request's identity
        selected = self._selected_attribute()
        keep = select if select is not None else (selected.attribute_id if selected is not None else None)
        self._submit(
            LoadAttributes(),
            lambda value: self._attributes_loaded(seq, keep, value),
            lambda error: self._attributes_failed(seq, error),
        )
        self._filter_inputs_changed()  # values, names or the attributes themselves changed

    def _attributes_loaded(self, seq: int, keep: str | None, value: object) -> bool:
        if seq != self._attributes_seq:
            return False  # a newer request exists (or the panel was cleared): this reply is obsolete
        assert isinstance(value, tuple)
        self._attributes = value
        self._fill_attributes(keep)
        return True

    def _attributes_failed(self, seq: int, error: ErrorInfo) -> None:
        if seq != self._attributes_seq:
            return
        self._clear_attributes()
        self._show(
            "error" if error.category == "internal" else "refusal", messages.attribute_error_text(error, error.reason)
        )

    def _clear_attributes(self) -> None:
        self._attributes_seq += 1  # a reply to any earlier request must not repopulate the cleared panel
        self._attributes = ()
        self.attributes.blockSignals(True)
        self.attributes.setRowCount(0)
        self.attributes.blockSignals(False)
        self._show_attribute_hints()
        self._update_actions()

    def _fill_attributes(self, keep: str | None) -> None:
        collator = QCollator(QLocale("es"))

        def by_name(a: AttributeDefinition, b: AttributeDefinition) -> int:
            """Spanish collation, then exact code points, then id (deterministic for equal-looking names)."""
            return (
                collator.compare(a.name, b.name)
                or (a.name > b.name) - (a.name < b.name)
                or (a.attribute_id > b.attribute_id) - (a.attribute_id < b.attribute_id)
            )

        ordered = sorted(self._attributes, key=cmp_to_key(by_name))
        self.attributes.blockSignals(True)
        self.attributes.setRowCount(0)
        current = -1
        for row, attribute in enumerate(ordered):
            self.attributes.insertRow(row)
            name = QTableWidgetItem(attribute.name)
            name.setData(ID_ROLE, attribute.attribute_id)
            name.setToolTip(attribute.description or attribute.name)
            kind = QTableWidgetItem(messages.attribute_type_label(attribute.value_type))
            count = QTableWidgetItem(str(attribute.value_count))
            count.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            for column, item in enumerate((name, kind, count)):
                self.attributes.setItem(row, column, item)
            if attribute.attribute_id == keep:
                current = row
        if current >= 0:
            self.attributes.setCurrentCell(current, 0)
        else:
            self.attributes.setCurrentCell(-1, -1)
        self.attributes.resizeRowsToContents()
        self.attributes.blockSignals(False)
        self._show_attribute_hints()
        self._update_actions()

    # -- the selected document's panel

    def _reload_document_attributes(self, *, new_document: bool = False) -> None:
        """Ask for the selected document's attributes. Every request advances the panel's sequence and the reply must
        also be for the document that is selected when it arrives, so an answer for document A never shows under B.
        The edit action is off until the fresh answer is in (a refresh keeps the old rows on screen meanwhile)."""
        self._doc_attrs_seq += 1
        seq = self._doc_attrs_seq
        self._doc_attrs = None
        document_id = self._selected_document_id()
        if new_document or document_id is None or not self._project_open:
            self._fill_document_attributes()
        if document_id is None or not self._project_open or self._closing:
            self._show_attribute_hints()
            self._update_actions()
            return
        self._submit(
            LoadDocumentAttributes(document_id),
            lambda value: self._document_attributes_loaded(seq, document_id, value),
            lambda error: self._document_attributes_failed(seq, document_id, error),
        )
        self._show_attribute_hints()
        self._update_actions()

    def _document_attributes_loaded(self, seq: int, document_id: DocumentId, value: object) -> bool:
        if seq != self._doc_attrs_seq or document_id != self._selected_document_id():
            return False  # a newer request exists, or another document is selected now: obsolete
        assert isinstance(value, DocumentAttributes)
        self._doc_attrs = value
        self._fill_document_attributes()
        self._show_attribute_hints()
        self._update_actions()
        return True

    def _document_attributes_failed(self, seq: int, document_id: DocumentId, error: ErrorInfo) -> None:
        if seq != self._doc_attrs_seq or document_id != self._selected_document_id():
            return
        self._clear_document_attributes()
        self._show(
            "error" if error.category == "internal" else "refusal", messages.attribute_error_text(error, error.reason)
        )

    def _clear_document_attributes(self) -> None:
        self._doc_attrs_seq += 1  # a reply to any earlier request must not repopulate the cleared panel
        self._doc_attrs = None
        self._fill_document_attributes()
        self._show_attribute_hints()
        self._update_actions()

    def _fill_document_attributes(self) -> None:
        """Show ``self._doc_attrs`` (or nothing). A missing value reads (sin valor); a boolean false reads No."""
        self.doc_attribute_table.setRowCount(0)
        shown = self._doc_attrs
        if shown is None:
            return
        collator = QCollator(QLocale("es"))

        def by_name(a: AttributeValueRow, b: AttributeValueRow) -> int:
            """Spanish collation, then exact code points, then id (deterministic for equal-looking names)."""
            return (
                collator.compare(a.name, b.name)
                or (a.name > b.name) - (a.name < b.name)
                or (a.attribute_id > b.attribute_id) - (a.attribute_id < b.attribute_id)
            )

        rows = sorted(shown.rows, key=cmp_to_key(by_name))
        for index, row in enumerate(rows):
            self.doc_attribute_table.insertRow(index)
            name = QTableWidgetItem(row.name)
            name.setData(ID_ROLE, row.attribute_id)
            name.setToolTip(row.description or row.name)
            kind = QTableWidgetItem(messages.attribute_type_label(row.value_type))
            value = QTableWidgetItem(messages.attribute_value_display(row.value_type, row.value))
            value.setToolTip(row.value if row.value is not None else messages.NO_VALUE_SHOWN)
            for column, item in enumerate((name, kind, value)):
                self.doc_attribute_table.setItem(index, column, item)
        self.doc_attribute_table.resizeRowsToContents()

    # -- definition commands

    def new_attribute(self) -> None:
        """Define an attribute: name, description and type (the type can be chosen only here)."""
        if not self._may_start_change() or not self._project_open:
            return
        answer = self._run_modal_prompt(
            lambda: self.prompts.attribute_form(self, messages.ATTRIBUTE_FORM_NEW, "", "", None)
        )
        if answer is not None:
            name, description, value_type = answer
            self._submit(
                CreateAttribute(name, description, value_type), self._attribute_created, self._attribute_failed
            )

    def _attribute_created(self, value: object) -> None:
        assert isinstance(value, str)
        self._show("info", messages.ATTRIBUTE_CREATED)
        self._reload_attributes(select=AttributeId(value))
        self._reload_document_attributes()
        self._retrieval_inputs_changed()

    def edit_attribute(self) -> None:
        """Rename an attribute or change its description; its type is shown and cannot be changed."""
        if not self._may_start_change() or not self._project_open:
            return
        attribute = self._selected_attribute()
        if attribute is None:
            self._show("refusal", messages.NO_ATTRIBUTE_SELECTED)
            return
        answer = self._run_modal_prompt(
            lambda: self.prompts.attribute_form(
                self, messages.ATTRIBUTE_FORM_EDIT, attribute.name, attribute.description, attribute.value_type
            )
        )
        if answer is None:
            return
        name, description, _type = answer
        if (name, description) == (attribute.name, attribute.description):
            self._show("info", messages.ATTRIBUTE_UNCHANGED)
            return
        self._submit(EditAttribute(attribute, name, description), self._attribute_edited, self._attribute_failed)

    def _attribute_edited(self, value: object) -> None:
        assert isinstance(value, AttributeChange)
        self._show("info", messages.ATTRIBUTE_EDITED if value.changed else messages.ATTRIBUTE_UNCHANGED)
        self._reload_attributes(select=value.attribute_id)
        self._reload_document_attributes()
        if value.changed:
            self._retrieval_inputs_changed()

    def delete_attribute(self) -> None:
        """Delete an attribute and its values after a confirmation that states how many values go."""
        if not self._may_start_change() or not self._project_open:
            return
        attribute = self._selected_attribute()
        if attribute is None:
            self._show("refusal", messages.NO_ATTRIBUTE_SELECTED)
            return
        if not self._run_modal_prompt(
            lambda: self.prompts.confirm_attribute_action(
                self,
                messages.ATTRIBUTE_DELETE_ACCEPT,
                messages.attribute_delete_confirmation(attribute.name, attribute.value_count),
                messages.ATTRIBUTE_DELETE_ACCEPT,
            )
        ):
            return
        self._submit(DeleteAttribute(attribute), self._attribute_deleted, self._attribute_failed)

    def _attribute_deleted(self, value: object) -> None:
        assert isinstance(value, AttributeDeletion)
        self._show("info", messages.attribute_deleted_text(value.removed_values))
        self._reload_attributes()
        self._reload_document_attributes()
        self._retrieval_inputs_changed()

    def _attribute_failed(self, error: ErrorInfo) -> None:
        """A refused or failed definition command: say why. A stale view or a vanished attribute also refreshes both
        panels, so the next attempt starts from what is stored."""
        self._show(
            "error" if error.category == "internal" else "refusal", messages.attribute_error_text(error, error.reason)
        )
        if self._project_open and not self._closing and error.code == "REFERENCE_NOT_FOUND":
            self._reload_attributes()
            self._reload_document_attributes()

    # -- value commands

    def edit_document_attributes(self) -> None:
        """Edit every attribute of the selected document in one dialog and save it as one change."""
        if not self._may_start_change() or not self._project_open:
            return
        document_id = self._selected_document_id()
        if document_id is None:
            self._show("refusal", messages.NO_DOCUMENT_FOR_ATTRIBUTES)
            return
        shown = self._doc_attrs
        if shown is None or shown.document_id != document_id:
            self._show("info", messages.ATTRIBUTES_NOT_LOADED)
            return
        if not shown.rows:
            self._show("refusal", messages.DEFINE_ATTRIBUTES_FIRST)
            return
        answer = self._run_modal_prompt(
            lambda: self.prompts.edit_document_attributes(self, self._document_names.get(document_id, ""), shown.rows)
        )
        if answer is None:
            return
        changes = {
            row.attribute_id: answer[row.attribute_id]
            for row in shown.rows
            if row.attribute_id in answer and answer[row.attribute_id] != row.value
        }
        if not changes:
            self._show("info", messages.ATTRIBUTE_UNCHANGED)
            return
        self._submit(SetDocumentAttributes(document_id, shown.stored, changes), self._values_saved, self._values_failed)

    def _values_saved(self, value: object) -> None:
        assert isinstance(value, DocumentValuesChange)
        self._show("info", messages.attribute_values_saved_text(value.added, value.replaced, value.cleared))
        self._reload_attributes()  # the value counts changed
        self._reload_document_attributes()
        if value.changed:
            self._retrieval_inputs_changed()

    def _values_failed(self, error: ErrorInfo) -> None:
        self._show(
            "error" if error.category == "internal" else "refusal",
            messages.attribute_error_text(error, error.reason, context="values"),
        )
        if self._project_open and not self._closing and error.code == "REFERENCE_NOT_FOUND":
            self._reload_attributes()
            self._reload_document_attributes()

    # --- navigation from coded results to the source passage (Stage 5.7) ---------------------------------------------

    def _coded_activated(self, item: QListWidgetItem) -> None:
        self.coded_quotations.setCurrentItem(item)
        self.go_to_coded_quotation()

    def go_to_coded_quotation(self) -> None:
        """Show the selected coded quotation in its own document, at its stored range (ids only, never text search)."""
        if self._closing or not self._project_open:
            return
        view = self._coded.get(self._selected_id(self.coded_quotations) or "")
        if view is None:
            self._show("refusal", messages.NO_CODED_QUOTATION)
            return
        self._navigate(view.document_id, view.quotation_id)

    def _navigate(self, document_id: DocumentId, quotation_id: QuotationId) -> None:
        row = next(
            (r for r in range(self.documents.count()) if self.documents.item(r).data(ID_ROLE) == document_id), None
        )
        if row is None:
            self._show("refusal", messages.DOCUMENT_NOT_LISTED)
            return
        self.show_document_tab()
        self._range_target = None
        self._search_highlight = None
        self._target = (document_id, quotation_id)  # replaces any earlier, still unfinished navigation
        if self.documents.currentRow() != row:
            self.documents.setCurrentRow(row)  # loads the document; _document_loaded applies the target
            return
        binding = self._binding
        if binding is not None and binding.document_id == document_id and binding.is_current(self.text_view):
            self._apply_target()
        elif self._document_request is None or self._document_request not in self._pending:
            self._document_selected(self.documents.item(row), None)  # no load under way (an earlier one failed)

    def _apply_target(self) -> None:
        """Select the navigation target in the shown document; ``_quotation_selected`` then checks that its stored
        revision is the one displayed, highlights it and scrolls it into view (or refuses, never re-anchoring)."""
        target, binding = self._target, self._binding
        if target is None or binding is None or binding.document_id != target[0]:
            return
        self._target = None
        for row in range(self.document_quotations.count()):
            item = self.document_quotations.item(row)
            if item.data(ID_ROLE) == target[1]:
                if self.document_quotations.currentRow() == row:
                    self._quotation_selected(item, None)  # already selected: navigate again
                else:
                    self.document_quotations.setCurrentRow(row)
                return
        self._show("warning", messages.QUOTATION_NOT_FOUND)

    # --- the quotation context preview (Stage A9.3c2b2) ---------------------------------------------------------

    def _context_page_visible(self) -> bool:
        return self.bottom_stack.currentWidget() is self.context_preview

    def _context_target(self) -> LoadQuotationContext | None:
        """The request the current selection of **Citas codificadas** asks for: the quotation and its full typed
        anchor (revision id, text hash, start, end; never a bare integer pair), or ``None`` when no valid coded
        quotation is selected or the project is not open."""
        if self._closing or not self._project_open:
            return None
        view = self._coded.get(self._selected_id(self.coded_quotations) or "")
        if view is None:
            return None
        try:
            anchor = CpRange(view.revision_id, view.revision_text_sha256, view.start, view.end)
        except InvalidRangeError:
            return None
        return LoadQuotationContext(view.quotation_id, anchor)

    @property
    def _context_in_flight(self) -> bool:
        """A ``LoadQuotationContext`` is outstanding. Read from ``_pending`` itself: the slot is occupied exactly until
        its reply has been taken off ``_pending``, whether that reply is applied or discarded."""
        return any(isinstance(p.request, LoadQuotationContext) for p in self._pending.values())

    def view_quotation_context(self) -> None:
        """**Ver contexto de la cita** (menu of the coded quotations, and Alt+Enter on that list): show the context page
        and ask for the context of the selected coded quotation. Enter and double-click are not touched. Nothing happens
        without a valid selection or an open project; the selection itself is never changed."""
        if self._context_target() is None:
            return
        self.show_retrieval_tab()
        self._context_origin = self.coded_quotations
        self._show_context_page()
        self._request_context()
        self.context_preview.focus_text()

    def _refresh_context(self) -> None:
        """The selection (or the list under it) changed: keep a visible context page in step. Nothing is asked while the
        attribute page is shown."""
        if self._context_page_visible():
            self._request_context()

    def _request_context(self) -> None:
        """Replace the one wanted request with the one for the current selection (a new sequence number, even for a
        quotation shown before), show the loading state at once, and submit it unless a request is outstanding."""
        request = self._context_target()
        if request is None:
            self._invalidate_context()
            return
        self._dismiss_context_dialog()
        self._context_seq += 1
        self._context_shown = None
        self._context_wanted = _ContextWanted(self._context_seq, self._generation, request)
        self.context_preview.show_loading()  # never the previous quotation's text under the new selection
        self._pump_context()

    def _invalidate_context(self) -> None:
        """Nothing is wanted or shown any more: every earlier request, outstanding or not, is obsolete (its reply is
        ignored) and the preview is empty. An open expanded window shows what is gone, so it is dismissed."""
        self._dismiss_context_dialog()
        self._context_seq += 1
        self._context_wanted = None
        self._context_shown = None
        if self.context_preview.state is not ContextPreviewState.EMPTY:
            self.context_preview.show_empty()

    def _pump_context(self) -> None:
        """Submit the wanted request if it is still wanted, valid and nothing is outstanding (single flight). Called
        after every reply, so the newest wish goes out as soon as the slot is free and older wishes never queue up."""
        wanted = self._context_wanted
        if wanted is None or self._context_in_flight:
            return
        if not self._context_is_current(wanted.seq, wanted.generation, wanted.request):
            self._context_wanted = None  # obsolete: dropped, never submitted
            return
        if any(isinstance(p.request, LIFECYCLE) for p in self._pending.values()):
            return  # a project is being closed or opened: asked for again (or reset) when its reply is in
        self._context_wanted = None
        request, seq, generation = wanted.request, wanted.seq, wanted.generation
        self._submit(
            request,
            lambda value: self._context_loaded(seq, generation, request, value),
            lambda error: self._context_failed(seq, generation, request, error),
        )

    def _context_is_current(self, seq: int, generation: int, request: LoadQuotationContext) -> bool:
        """Whether a wish or a reply for ``request`` still describes what the window shows: the newest sequence number,
        this project generation, the context page visible and the selection still the very quotation **and** anchor
        that was requested."""
        return (
            not self._closing
            and self._project_open
            and generation == self._generation
            and seq == self._context_seq
            and self._context_page_visible()
            and self._context_target() == request
        )

    def _context_loaded(self, seq: int, generation: int, request: LoadQuotationContext, value: object) -> bool:
        if not self._context_is_current(seq, generation, request):
            return False  # stale: a newer wish exists, the project or the selection or the page changed
        view = self._coded[request.quotation_id]
        if (
            not isinstance(value, QuotationContext)
            or value.quotation_id != request.quotation_id
            or value.anchor != request.anchor
            or value.document_id != view.document_id
        ):
            self._context_failure(messages.CONTEXT_MISMATCH, "error")  # a reply that does not say what was asked
            return True
        name = self._document_names.get(view.document_id, "")  # the name the window knows; never guessed
        self.context_preview.show_context(value, name, can_navigate=self._can_go_to_context(value))
        self._context_shown = _ContextShown(seq, generation, request, value)
        self._sync_expand_control()
        return True

    def _context_failed(self, seq: int, generation: int, request: LoadQuotationContext, error: ErrorInfo) -> bool:
        if not self._context_is_current(seq, generation, request):
            return False  # a stale error changes nothing: no banner, no message over a newer result
        kind = "error" if error.category == "internal" or error.integrity else "refusal"
        self._context_failure(messages.context_error_text(error, error.reason), kind)
        return True

    def _context_failure(self, text: str, kind: str) -> None:
        self._context_shown = None
        self.context_preview.show_failure(text)  # the body is empty of context text: nothing unverified is shown
        self._show(kind, text)

    def _can_go_to_context(self, context: QuotationContext) -> bool:
        """ "Ir a la cita" is offered only for a quotation of the document's current revision whose document is listed
        (the viewer shows the current revision; a historical range is never approximated in it)."""
        return (
            not self._closing
            and self._project_open
            and context.is_current_revision
            and any(self.documents.item(r).data(ID_ROLE) == context.document_id for r in range(self.documents.count()))
        )

    def _go_to_context_quotation(self) -> None:
        """ "Ir a la cita" of the preview: the existing id-based navigation, after the verified context on screen is
        revalidated against the project generation, the selection, the quotation identity and the current revision."""
        shown = self._context_shown
        if shown is None or self.context_preview.state is not ContextPreviewState.CONTEXT:
            return
        if (
            shown.generation != self._generation
            or shown.seq != self._context_seq
            or not self._context_page_visible()
            or self._context_target() != shown.request
            or not self._can_go_to_context(shown.context)
        ):
            return
        view = self._coded.get(shown.request.quotation_id)
        if view is None or view.document_id != shown.context.document_id:
            return
        self._navigate(view.document_id, view.quotation_id)

    # --- the expanded context window "Ampliar contexto" (Stage A9.3c2b3) ------------------------------------------

    def _verified_context_shown(self) -> _ContextShown | None:
        """The verified context on screen, but only while it still describes what the window shows: a successful
        preview, the project open and not closing, the same project generation and request sequence, the context page
        visible and the selection still the very quotation and full typed anchor that was verified. Otherwise
        ``None``: nothing cached is ever shown again."""
        shown = self._context_shown
        if (
            shown is None
            or self._closing
            or not self._project_open
            or self.context_preview.state is not ContextPreviewState.CONTEXT
            or shown.generation != self._generation
            or shown.seq != self._context_seq
            or not self._context_page_visible()
            or self._context_target() != shown.request
        ):
            return None
        return shown

    def _sync_expand_control(self) -> None:
        """**Ampliar contexto** is enabled exactly while a still-current verified context is on screen."""
        self.context_preview.set_expand_enabled(self._verified_context_shown() is not None)

    def expand_context(self) -> None:
        """**Ampliar contexto**: read the verified context on screen in a modal window. It uses the context the window
        already holds (no request, no read, no recomputation) and changes nothing: not the selection, not the page.
        **Ir a la cita** closes it and navigates afterwards, only after revalidating."""
        if self._context_dialog is not None:
            return  # one expanded window at a time
        shown = self._verified_context_shown()
        if shown is None:
            self._sync_expand_control()  # stale: the control goes with it, nothing is opened
            return
        launcher = self.context_preview.expand_button
        name = self._document_names.get(shown.context.document_id, "")
        dialog = ContextDialog(self, shown.context, name, can_navigate=self._can_go_to_context(shown.context))
        self._context_dialog, self._context_dialog_shown = dialog, shown
        try:
            dialog.exec()
        finally:
            self._context_dialog, self._context_dialog_shown = None, None
        navigate = dialog.wants_navigation and not dialog.dismissed
        dialog.deleteLater()
        if navigate and self._context_shown is shown:
            self._go_to_context_quotation()  # the dialog is closed; revalidates everything before navigating
            return
        self._restore_focus_after_dialog(launcher)

    def _guard_context_dialog(self) -> None:
        """Called whenever the window's state is refreshed: an open expanded window whose verified context is no longer
        the current one (selection, generation, sequence, page, project) is dismissed."""
        if self._context_dialog is not None and self._verified_context_shown() is not self._context_dialog_shown:
            self._dismiss_context_dialog()

    def _dismiss_context_dialog(self) -> None:
        """Close the expanded window, if open, without navigating and without keeping the verified context."""
        dialog = self._context_dialog
        if dialog is None:
            return
        self._context_dialog, self._context_dialog_shown = None, None
        with contextlib.suppress(RuntimeError):  # already deleted
            dialog.dismiss()

    def _restore_focus_after_dialog(self, launcher: QWidget) -> None:
        """Back to the control that opened the window if it is still valid and visible; otherwise to the preview's text
        when that page is still showing. Never to a destroyed widget, and nothing when the project is gone."""
        if self._closing or not self._project_open:
            return
        with contextlib.suppress(RuntimeError):
            if launcher.isVisible() and launcher.isEnabled():
                launcher.setFocus(Qt.FocusReason.OtherFocusReason)
            elif self._context_page_visible():
                self.context_preview.focus_text()

    def _escape_in_preview(self) -> None:
        """Escape in the overview leaves the context page, except while the expanded window is open: that Escape is the
        window's own (it closes the window) and must not also change the bottom page."""
        if self._context_dialog is None:
            self._leave_context_page()

    def _leave_context_page(self) -> None:
        """Back to the attribute page (Escape in the preview, or **Volver a atributos**). When the page was opened from
        the coded quotations the focus returns to that list, with its selection untouched; if it is no longer usable,
        or the page was opened some other way, to the attribute table."""
        origin, self._context_origin = self._context_origin, None
        usable = (
            origin is not None
            and self._project_open
            and not self._closing
            and origin.isVisible()
            and origin.isEnabled()
        )
        self._invalidate_context()
        self._show_bottom_page(self.attribute_panel, origin if usable and origin is not None else self.attributes)

    # --- removing one coding, applying codes and Ctrl+K (handlers live in coding_controller.CodingController) ---------

    def remove_coding(self) -> None:
        self.coding.remove_coding()

    def apply_code(self) -> None:
        self.coding.apply_code()

    def _code_applied(self, document_id: DocumentId, quotation_id: QuotationId, code_id: CodeId | None = None) -> None:
        self.coding._code_applied(document_id, quotation_id, code_id)

    def code_selected_passage(self) -> None:
        self.coding.code_selected_passage()

    # --- safe deletion commands (Tier A A5/A6) ----------------------------------------------------------------------

    def _deletion_impact_failed(self, error: ErrorInfo, *, refresh: Callable[[], None] | None = None) -> bool:
        self._show(
            "error" if error.category == "internal" else "refusal",
            messages.deletion_error_text(error, error.reason),
        )
        if error.code == "REFERENCE_NOT_FOUND" and self._project_open and not self._closing and refresh is not None:
            refresh()
        return True

    def _deletion_failed(self, error: ErrorInfo, *, refresh: Callable[[], None] | None = None) -> None:
        self._show(
            "error" if error.category == "internal" else "refusal",
            messages.deletion_error_text(error, error.reason),
        )
        if error.code == "REFERENCE_NOT_FOUND" and self._project_open and not self._closing and refresh is not None:
            refresh()

    def _focus_deletion_fallback(self, preferred: QWidget | None, fallback: QWidget | None = None) -> None:
        """Give focus to a deterministic visible fallback after the deleted item's widget or row is gone."""
        if self._closing or not self._project_open:
            return
        for candidate in (preferred, fallback, self.text_view, self.documents):
            if candidate is None:
                continue
            with contextlib.suppress(RuntimeError):
                if (
                    candidate.isVisible()
                    and candidate.isEnabled()
                    and candidate.focusPolicy() != Qt.FocusPolicy.NoFocus
                ):
                    candidate.setFocus(Qt.FocusReason.OtherFocusReason)
                    return

    @staticmethod
    def _neighbor_id(widget: QListWidget, current_id: str) -> str | None:
        items = [str(widget.item(i).data(ID_ROLE)) for i in range(widget.count())]
        if current_id not in items:
            return None
        index = items.index(current_id)
        for candidate in range(index + 1, widget.count()):
            if not widget.item(candidate).isHidden():
                return items[candidate]
        for candidate in range(index - 1, -1, -1):
            if not widget.item(candidate).isHidden():
                return items[candidate]
        if index + 1 < len(items):
            return items[index + 1]
        return items[index - 1] if index > 0 else None

    def _refresh_memos_after_deletion(self) -> None:
        if not self._project_open or self._closing:
            return
        if self._memos_loaded_once:
            self._reload_memos(keep_editor=True)
            self._refresh_open_memo_links()
        elif self.is_memos_tab_active():
            self._reload_memos()

    def _code_fallback_after(self, code_id: CodeId) -> CodeId | None:
        ordered = self.codes.code_ids()
        if code_id not in ordered:
            return None
        node = self.codes.node(code_id)
        if node is not None and node.parent_id is not None and self.codes.node(node.parent_id) is not None:
            return node.parent_id
        index = ordered.index(code_id)
        if index + 1 < len(ordered):
            return CodeId(ordered[index + 1])
        return CodeId(ordered[index - 1]) if index > 0 else None

    def delete_code(self) -> None:
        """Request the exact impact of deleting the selected code, confirm it and delete it safely."""
        if not self._may_start_change() or not self._project_open:
            return
        node = self.codes.current_node()
        if node is None:
            self._show("refusal", messages.SELECTION["no_code"])
            return
        generation = self._generation
        invoker = QApplication.focusWidget() or self.codes
        self._submit(
            LoadCodeDeletionImpact(node.code_id),
            lambda value: self._code_delete_impact_loaded(value, generation, invoker),
            lambda error: self._deletion_impact_failed(error, refresh=self._refresh_codebook),
        )

    def _code_delete_impact_loaded(self, value: object, generation: int, invoker: QWidget | None) -> bool:
        if generation != self._generation or self._closing or not self._project_open:
            return False
        assert isinstance(value, CodeDeletionImpact)
        if self.codes.current_code_id() != value.code_id:
            return False
        if not self._may_start_change():
            return True
        confirmed = self._run_modal_prompt(
            lambda: self.prompts.confirm_deletion_action(
                self,
                messages.DELETE_CODE.rstrip("\u2026"),
                messages.code_delete_confirmation(
                    value.name,
                    codings=value.codings,
                    child_codes=value.child_codes,
                    memo_links=value.memo_links,
                ),
                messages.DELETE_CODE_ACCEPT,
            ),
            invoker=invoker,
        )
        if not confirmed:
            if self._project_open and not self._closing:
                self._show("info", messages.DELETION_CANCELLED)
            return True
        if self._closing or not self._project_open or generation != self._generation or not self._may_start_change():
            return True
        fallback = self._code_fallback_after(value.code_id)
        self._submit(
            DeleteCode(value),
            lambda deleted: self._code_deleted(deleted, fallback),
            lambda error: self._deletion_failed(error, refresh=self._refresh_codebook),
        )
        return True

    def _code_deleted(self, value: object, fallback: CodeId | None) -> None:
        assert isinstance(value, CodeDeletion)
        self._show(
            "info",
            messages.code_deleted_text(value.removed_codings, value.reparented_children, value.removed_memo_links),
        )
        self._reload_codes(select=fallback)
        binding = self._binding
        if binding is not None:
            quotation = self._selected_id(self.document_quotations)
            self._reload_quotations(binding.document_id, None if quotation is None else QuotationId(quotation))
        self._refresh_memos_after_deletion()
        self._focus_deletion_fallback(
            self.codes if fallback is not None else None,
            self.text_view if fallback is not None else self.documents,
        )

    def delete_quotation(self) -> None:
        """Request the exact impact of deleting the active quotation, confirm it and delete it safely."""
        if not self._may_start_change() or not self._project_open:
            return
        view = self._active_quotation_view()
        if view is None:
            self._show(
                "refusal",
                messages.NO_CODED_QUOTATION if self.is_retrieval_tab_active() else messages.SELECTION["no_quotation"],
            )
            return
        generation = self._generation
        retrieval_active = self.is_retrieval_tab_active()
        default_invoker = self.coded_quotations if retrieval_active else self.document_quotations
        invoker = QApplication.focusWidget() or default_invoker
        quotation_id = view.quotation_id
        document_id = view.document_id
        self._submit(
            LoadQuotationDeletionImpact(quotation_id),
            lambda value: self._quotation_delete_impact_loaded(
                value, quotation_id, retrieval_active, generation, invoker
            ),
            lambda error: self._deletion_impact_failed(
                error, refresh=lambda: self._refresh_codings(document_id, quotation_id)
            ),
        )

    def _quotation_delete_impact_loaded(
        self,
        value: object,
        target_id: QuotationId,
        retrieval_active: bool,
        generation: int,
        invoker: QWidget | None,
    ) -> bool:
        if generation != self._generation or self._closing or not self._project_open:
            return False
        assert isinstance(value, QuotationDeletionImpact)
        active = self._active_quotation_view()
        if value.quotation_id != target_id or active is None or active.quotation_id != target_id:
            return False
        if not self._may_start_change():
            return True
        confirmed = self._run_modal_prompt(
            lambda: self.prompts.confirm_deletion_action(
                self,
                messages.DELETE_QUOTATION.rstrip("\u2026"),
                messages.quotation_delete_confirmation(
                    _preview(active), codings=value.codings, memo_links=value.memo_links
                ),
                messages.DELETE_QUOTATION_ACCEPT,
            ),
            invoker=invoker,
        )
        if not confirmed:
            if self._project_open and not self._closing:
                self._show("info", messages.DELETION_CANCELLED)
            return True
        if self._closing or not self._project_open or generation != self._generation or not self._may_start_change():
            return True
        doc_fallback = self._neighbor_id(self.document_quotations, str(value.quotation_id))
        coded_fallback = self._neighbor_id(self.coded_quotations, str(value.quotation_id))
        self._submit(
            DeleteQuotation(value),
            lambda deleted: self._quotation_deleted(deleted, doc_fallback, coded_fallback, retrieval_active),
            lambda error: self._deletion_failed(
                error, refresh=lambda: self._refresh_codings(active.document_id, target_id)
            ),
        )
        return True

    def _quotation_deleted(
        self,
        value: object,
        doc_fallback: str | None,
        coded_fallback: str | None,
        retrieval_active: bool,
    ) -> None:
        assert isinstance(value, QuotationDeletion)
        self._show("info", messages.quotation_deleted_text(value.removed_codings, value.removed_memo_links))
        binding = self._binding
        if binding is not None and binding.document_id == value.document_id:
            self._reload_quotations(value.document_id, None if doc_fallback is None else QuotationId(doc_fallback))
        code = self.codes.current_code_id()
        if code is not None:
            self._reload_coded(CodeId(code))
        self._comparison_codings_changed()
        self._refresh_memos_after_deletion()
        if retrieval_active and self.is_retrieval_tab_active():
            retrieval_preferred = self.coded_quotations if coded_fallback is not None else self.retrieval_filter_button
            self._focus_deletion_fallback(retrieval_preferred, self.coded_quotations)
        else:
            document_preferred = self.document_quotations if doc_fallback is not None else self.text_view
            self._focus_deletion_fallback(document_preferred, self.text_view)

    def delete_document(self) -> None:
        """Request the exact impact of deleting the selected document, confirm it and delete it safely."""
        if not self._may_start_change() or not self._project_open:
            return
        document_id = self._selected_document_id()
        if document_id is None:
            self._show("refusal", messages.SELECTION["no_document"])
            return
        generation = self._generation
        invoker = QApplication.focusWidget() or self.documents
        self._submit(
            LoadDocumentDeletionImpact(document_id),
            lambda value: self._document_delete_impact_loaded(value, generation, invoker),
            lambda error: self._deletion_impact_failed(error, refresh=self._reload_documents),
        )

    def _document_delete_impact_loaded(self, value: object, generation: int, invoker: QWidget | None) -> bool:
        if generation != self._generation or self._closing or not self._project_open:
            return False
        assert isinstance(value, DocumentDeletionImpact)
        if self._selected_document_id() != value.document_id:
            return False
        if not self._may_start_change():
            return True
        confirmed = self._run_modal_prompt(
            lambda: self.prompts.confirm_deletion_action(
                self,
                messages.DELETE_DOCUMENT.rstrip("\u2026"),
                messages.document_delete_confirmation(
                    value.name,
                    quotations=value.quotations,
                    codings=value.codings,
                    memo_links=value.memo_links,
                    group_memberships=value.group_memberships,
                    attribute_values=value.attribute_values,
                    revisions=value.revisions,
                ),
                messages.DELETE_DOCUMENT_ACCEPT,
            ),
            invoker=invoker,
        )
        if not confirmed:
            if self._project_open and not self._closing:
                self._show("info", messages.DELETION_CANCELLED)
            return True
        if self._closing or not self._project_open or generation != self._generation or not self._may_start_change():
            return True
        fallback = self._neighbor_id(self.documents, str(value.document_id))
        self._submit(
            DeleteDocument(value),
            lambda deleted: self._document_deleted(deleted, fallback),
            lambda error: self._deletion_failed(error, refresh=self._reload_documents),
        )
        return True

    def _document_deleted(self, value: object, fallback: str | None) -> None:
        assert isinstance(value, DocumentDeletion)
        self._show(
            "info",
            messages.document_deleted_text(
                value.removed_quotations,
                value.removed_codings,
                value.removed_memo_links,
                value.removed_group_memberships,
                value.removed_attribute_values,
                value.removed_revisions,
            ),
        )
        self._reload_documents(select=None if fallback is None else DocumentId(fallback))
        if fallback is None:
            self._document_selected(None, None)
        self._reload_codes()
        self._reload_groups()
        self._reload_attributes()
        self._retrieval_inputs_changed()
        self._refresh_memos_after_deletion()
        self._focus_deletion_fallback(self.documents, self.text_view)

    @staticmethod
    def _selected_id(widget: QListWidget) -> str | None:
        item = widget.currentItem()
        return None if item is None else str(item.data(ID_ROLE))

    # --- acting author (a provenance label, not an identity) ---------------------------------------------------------

    def _reload_authors(self) -> None:
        self._submit(LoadAuthors(), self._authors_loaded)

    def _authors_loaded(self, value: object) -> None:
        assert isinstance(value, tuple)
        self.author_combo.blockSignals(True)
        self.author_combo.clear()
        for author in value:
            assert isinstance(author, AuthorView)
            self.author_combo.addItem(author.display_name, author.author_id)
            if author.acting:
                self._acting_author = author.author_id
                self.author_combo.setCurrentIndex(self.author_combo.count() - 1)
        self.author_combo.blockSignals(False)

    def _show_acting_author(self) -> None:
        self.author_combo.blockSignals(True)
        self.author_combo.setCurrentIndex(self.author_combo.findData(self._acting_author))
        self.author_combo.blockSignals(False)

    def _author_chosen(self, index: int) -> None:
        if index < 0:
            return
        chosen = AuthorId(str(self.author_combo.itemData(index)))
        if chosen == self._acting_author:
            return
        if not self._may_start_change() or not self._project_open:
            self._show_acting_author()
            return
        self._submit(SelectAuthor(chosen), self._author_selected, self._author_not_selected)

    def _author_selected(self, value: object) -> None:
        self._acting_author = AuthorId(str(value))
        self._show("info", messages.AUTHOR_SELECTED)
        self._reload_authors()

    def _author_not_selected(self, error: ErrorInfo) -> None:
        self._show_error(error)
        self._reload_authors()

    def add_author(self) -> None:
        if not self._may_start_change() or not self._project_open:
            return
        name = self._run_modal_prompt(lambda: self.prompts.author_name(self))
        if name is not None:
            self._submit(AddAuthor(name), self._author_added)

    def _author_added(self, value: object) -> None:
        author_id = AuthorId(str(value))
        self._submit(SelectAuthor(author_id), self._added_author_selected, self._author_not_selected)

    def _added_author_selected(self, value: object) -> None:
        self._acting_author = AuthorId(str(value))
        self._show("info", messages.AUTHOR_ADDED)
        self._reload_authors()

    # --- export (read-only for the project; writes one new file) ----------------------------------------------------

    def export_results(self) -> None:
        if not self._may_start_change() or not self._project_open:
            return
        choice = self._run_modal_prompt(lambda: self.prompts.export_destination(self))
        if choice is None:
            return
        path, export_format = choice
        if self._submit(ExportResults(path, export_format), self._exported, self._export_failed) is not None:
            self._show("info", messages.EXPORT_STARTED)

    def _exported(self, value: object) -> None:
        if isinstance(value, NothingToExport):
            self._show("info", messages.NOTHING_TO_EXPORT)
            return
        assert isinstance(value, ExportSummary)
        self._show("warning" if value.truncated_cells else "info", messages.export_completed_text(value))

    def _export_failed(self, error: ErrorInfo) -> None:
        self._show("error" if error.category == "internal" else "refusal", messages.export_error_text(error))

    def export_shown_retrieval(self) -> None:
        """Export the retrieval the panel shows (Stage A9.4): read-only for the project, writes one new file. Only a
        valid, fully loaded result can be exported. The destination dialog is modal and the event loop keeps running
        under it, so the eligibility is checked again when it returns, **before** anything is submitted: a result that
        was superseded meanwhile is discarded with its destination. The worker then reads the retrieval again and
        refuses a result that changed in the project."""
        if not self._may_start_change() or not self._project_open:
            return
        shown = self._exportable_retrieval()
        if shown is None:
            self._show("info", messages.RETRIEVAL_EXPORT_UNAVAILABLE)
            return
        if shown.is_empty:
            self._show("info", messages.RETRIEVAL_EXPORT_NOTHING)  # nothing to write: no destination is asked for
            return
        generation = self._generation
        choice = self._run_modal_prompt(lambda: self.prompts.retrieval_destination(self))
        if choice is None:
            return
        if generation != self._generation or self._exportable_retrieval() is not shown:
            self._show("info", messages.RETRIEVAL_EXPORT_SUPERSEDED)  # nothing is submitted, nothing else is exported
            return
        path, export_format = choice
        request = ExportRetrieval(path, export_format, shown)
        if self._submit(request, self._retrieval_exported, self._retrieval_export_failed) is not None:
            self._show("info", messages.RETRIEVAL_EXPORT_STARTED)

    def _retrieval_exported(self, value: object) -> None:
        if isinstance(value, NothingRetrieved):
            self._show("info", messages.RETRIEVAL_EXPORT_NOTHING)
            return
        assert isinstance(value, RetrievalExportSummary)
        self._show("warning" if value.truncated_cells else "info", messages.retrieval_export_completed_text(value))

    def _retrieval_export_failed(self, error: ErrorInfo) -> None:
        self._show(
            "error" if error.category == "internal" else "refusal",
            messages.retrieval_export_error_text(error, error.reason),
        )
        if error.code == "CONSTRAINT_VIOLATION" and error.reason == "retrieval_changed":
            code = self.codes.current_code_id()  # the list no longer matches the project: show the current one
            if code is not None and self._project_open and not self._closing:
                self._clear_coded()
                self._update_actions()
                self._reload_coded(CodeId(code))

    def export_codebook(self) -> None:
        """Export every code with its metadata (Stage 5.9): read-only for the project, writes one new file."""
        if not self._may_start_change() or not self._project_open:
            return
        choice = self._run_modal_prompt(lambda: self.prompts.codebook_destination(self))
        if choice is None:
            return
        path, export_format = choice
        if self._submit(ExportCodebook(path, export_format), self._codebook_exported, self._export_failed) is not None:
            self._show("info", messages.CODEBOOK_STARTED)

    def _codebook_exported(self, value: object) -> None:
        if isinstance(value, EmptyCodebook):
            self._show("info", messages.CODEBOOK_EMPTY)
            return
        assert isinstance(value, CodebookSummary)
        self._show("warning" if value.truncated_cells else "info", messages.codebook_completed_text(value))

    def export_current_memo(self) -> None:
        """Export the currently loaded memo with verified linked evidence to Markdown (Stage A12.3)."""
        if not self._may_start_change() or not self._project_open:
            return
        if self.memos_panel.mode != "loaded" or self.memos_panel.loaded_detail is None:
            self._show("info", messages.MEMO_EXPORT_UNAVAILABLE)
            return
        memo_id = self.memos_panel.loaded_detail.memo_id
        invoker = QApplication.focusWidget() or self.focusWidget()

        def proceed() -> None:
            if not self._project_open or self._closing or not self._may_start_change():
                return
            detail = self.memos_panel.loaded_detail
            if self.memos_panel.mode != "loaded" or detail is None or detail.memo_id != memo_id:
                self._show("info", messages.MEMO_EXPORT_UNAVAILABLE)
                return
            generation = self._generation
            path = self._run_modal_prompt(
                lambda: self.prompts.memo_export_destination(self, single=True),
                invoker=invoker,
            )
            if path is None:
                return
            current_detail = self.memos_panel.loaded_detail
            if (
                generation != self._generation
                or not self._project_open
                or self._closing
                or self.change_pending
                or self.memos_panel.mode != "loaded"
                or current_detail is None
                or current_detail.memo_id != memo_id
                or self.memos_panel.is_dirty()
            ):
                self._show("info", messages.MEMO_EXPORT_SUPERSEDED)
                return
            if self._submit(ExportMemos(path, memo_id=memo_id), self._memos_exported, self._memos_export_failed):
                self._show("info", messages.MEMO_EXPORT_STARTED)

        self._guard_unsaved_memo(proceed, reload_before_continue=True)

    def export_all_memos(self) -> None:
        """Export all memos with verified linked evidence to Markdown (Stage A12.3)."""
        if not self._may_start_change() or not self._project_open:
            return
        invoker = QApplication.focusWidget() or self.focusWidget()

        def proceed() -> None:
            if not self._project_open or self._closing or not self._may_start_change():
                return
            generation = self._generation
            path = self._run_modal_prompt(
                lambda: self.prompts.memo_export_destination(self, single=False),
                invoker=invoker,
            )
            if path is None:
                return
            if generation != self._generation or not self._project_open or self._closing or self.change_pending:
                self._show("info", messages.MEMO_EXPORT_SUPERSEDED)
                return
            if self._submit(ExportMemos(path, memo_id=None), self._memos_exported, self._memos_export_failed):
                self._show("info", messages.MEMO_EXPORT_STARTED)

        self._guard_unsaved_memo(proceed, reload_before_continue=True)

    def _memos_exported(self, value: object) -> None:
        if isinstance(value, NothingToExportMemos):
            self._show("info", messages.MEMO_EXPORT_NOTHING)
            return
        assert isinstance(value, MemoExportSummary)
        self._show("info", messages.memo_export_completed_text(value))

    def _memos_export_failed(self, error: ErrorInfo) -> None:
        self._show(
            "error" if error.category == "internal" or error.integrity else "refusal",
            messages.memo_export_error_text(error, error.reason, entity=error.entity),
        )
        if error.code == "REFERENCE_NOT_FOUND" and error.entity == "memo" and self._project_open and not self._closing:
            self._reload_memos()

    def export_search_results(self) -> None:
        """Export the shown KWIC search results (XLSX, CSV or Markdown) with post-dialog staleness guard (A12.3)."""
        if not self._may_start_change() or not self._project_open:
            return
        shown = self._exportable_search()
        if shown is None:
            self._show("info", messages.SEARCH_EXPORT_UNAVAILABLE)
            return
        if shown.is_empty:
            self._show("info", messages.SEARCH_EXPORT_NOTHING)
            return
        generation = self._generation
        choice = self._run_modal_prompt(lambda: self.prompts.search_export_destination(self))
        if choice is None:
            return
        if generation != self._generation or self._exportable_search() is not shown:
            self._show("info", messages.SEARCH_EXPORT_SUPERSEDED)
            return
        path, export_format = choice
        request = ExportSearchResults(path, export_format, shown)
        if self._submit(request, self._search_exported, self._search_export_failed) is not None:
            self._show("info", messages.SEARCH_EXPORT_STARTED)

    def _search_exported(self, value: object) -> None:
        if isinstance(value, NothingToExportSearch):
            self._show("info", messages.SEARCH_EXPORT_NOTHING)
            return
        assert isinstance(value, SearchExportSummary)
        kind = "warning" if (value.truncated or value.truncated_cells) else "info"
        self._show(kind, messages.search_export_completed_text(value))

    def _search_export_failed(self, error: ErrorInfo) -> None:
        self._show(
            "error" if error.category == "internal" or error.integrity else "refusal",
            messages.search_export_error_text(error, error.reason),
        )
        if (
            error.category != "internal"
            and error.code == "CONSTRAINT_VIOLATION"
            and error.reason == "search_changed"
            and self._project_open
            and not self._closing
            and self._search_active_query is not None
        ):
            self._submit_search(self._search_active_query, self._search_criteria, offset=0, append=False)

    def export_comparison(self) -> None:
        """Export the shown comparative retrieval (XLSX, CSV or Markdown) with post-dialog staleness guard (A12.3)."""
        if not self._may_start_change() or not self._project_open:
            return
        shown = self._exportable_comparison()
        if shown is None:
            self._show("info", messages.COMPARISON_EXPORT_UNAVAILABLE)
            return
        if shown.is_empty:
            self._show("info", messages.COMPARISON_EXPORT_NOTHING)
            return
        generation = self._generation
        choice = self._run_modal_prompt(lambda: self.prompts.comparative_export_destination(self))
        if choice is None:
            return
        if generation != self._generation or self._exportable_comparison() is not shown:
            self._show("info", messages.COMPARISON_EXPORT_SUPERSEDED)
            return
        path, export_format = choice
        request = ExportComparison(path, export_format, shown)
        if self._submit(request, self._comparison_exported, self._comparison_export_failed) is not None:
            self._show("info", messages.COMPARISON_EXPORT_STARTED)

    def _comparison_exported(self, value: object) -> None:
        if isinstance(value, NothingToExportComparison):
            self._show("info", messages.COMPARISON_EXPORT_NOTHING)
            return
        assert isinstance(value, ComparativeExportSummary)
        self._show("warning" if value.truncated_cells else "info", messages.comparative_export_completed_text(value))

    def _comparison_export_failed(self, error: ErrorInfo) -> None:
        self._show(
            "error" if error.category == "internal" or error.integrity else "refusal",
            messages.comparative_export_error_text(error, error.reason),
        )
        if (
            error.category != "internal"
            and error.code == "CONSTRAINT_VIOLATION"
            and error.reason == "comparison_changed"
            and self._project_open
            and not self._closing
            and self._comparison_query is not None
        ):
            self._submit_comparison(self._comparison_query)

    def export_refi_qda(self) -> None:
        """Export the strict textual project subset as a REFI-QDA 1.0 ``.qdpx`` package (Stage A12.3)."""
        if not self._may_start_change() or not self._project_open:
            return
        invoker = QApplication.focusWidget() or self.focusWidget()
        generation = self._generation
        path = self._run_modal_prompt(lambda: self.prompts.refi_export_destination(self), invoker=invoker)
        if path is None:
            return
        if generation != self._generation or not self._project_open or self._closing or not self._may_start_change():
            return
        if (
            self._submit(
                ExportRefiQda(path),
                lambda value: self._refi_exported(value, invoker),
                self._refi_export_failed,
            )
            is not None
        ):
            self._show("info", messages.REFI_EXPORT_STARTED)

    def _refi_exported(self, value: object, invoker: QWidget | None) -> None:
        assert isinstance(value, RefiExportSummary)
        self._show("warning" if value.report.has_warnings else "info", messages.refi_export_completed_text(value))
        if value.report.has_warnings:
            self._show_refi_report(value, invoker)

    def _show_refi_report(self, summary: RefiExportSummary, invoker: QWidget | None) -> None:
        if self._closing or not self._project_open:
            return
        self._dismiss_refi_report_dialog()
        report_text = messages.refi_export_report_text(summary)
        self.prompts.show_refi_export_report(self, messages.REFI_REPORT_TITLE, report_text, summary)
        self._restore_focus_widget(invoker)

    def _dismiss_refi_report_dialog(self) -> None:
        dialog = self._refi_report_dialog
        if dialog is not None:
            self._refi_report_dialog = None
            with contextlib.suppress(RuntimeError):
                dialog.dismiss()
        for child in self.findChildren(RefiExportReportDialog):
            with contextlib.suppress(RuntimeError):
                child.dismiss()

    def open_licenses_dialog(self) -> None:
        """Show the modal read-only About / Third-Party Licenses dialog (Stage A14.2)."""
        if self._closing or self._licenses_dialog is not None:
            return

        def show_dialog() -> None:
            dialog = LicensesDialog(self)
            self._licenses_dialog = dialog
            try:
                dialog.exec()
            finally:
                if self._licenses_dialog is dialog:
                    self._licenses_dialog = None
                dialog.deleteLater()

        self._run_modal_prompt(show_dialog, require_project=False)

    def _dismiss_licenses_dialog(self) -> None:
        dialog = self._licenses_dialog
        if dialog is not None:
            self._licenses_dialog = None
            with contextlib.suppress(RuntimeError):
                dialog.dismiss()
        for child in self.findChildren(LicensesDialog):
            with contextlib.suppress(RuntimeError):
                child.dismiss()

    def _refi_export_failed(self, error: ErrorInfo) -> None:
        self._show(
            "error" if error.category == "internal" or error.integrity else "refusal",
            messages.refi_export_error_text(
                error,
                error.reason,
                entity=error.entity,
                field=error.field,
                codepoint=error.codepoint,
            ),
        )

    # --- incidental focus (Stage A9.3c3.2) ---------------------------------------------------------------------------

    #: The focus reasons that are not a person's own move into the list: the window becoming active again (for example
    #: after a modal window closed) and the program giving a control its focus back. Tab, Shift+Tab and the mouse are
    #: the person's.
    _INCIDENTAL_FOCUS: Final = (
        Qt.FocusReason.ActiveWindowFocusReason,
        Qt.FocusReason.OtherFocusReason,
        Qt.FocusReason.PopupFocusReason,
    )

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # Qt override
        """Qt's item view makes its first row current when it gets the focus with no current row, for any reason but
        a mouse click, and the window then loads that document. A focus that comes back by itself (a modal window
        closed, the window was activated again) must not choose a document the person never chose: for those
        reasons, and only while no document is current, the view handles the focus without that automatic choice.
        Tab, Shift+Tab and the mouse reach the view unchanged, and so does every focus while a document is current."""
        if (
            watched is self.documents
            and event.type() == QEvent.Type.FocusIn
            and isinstance(event, QFocusEvent)
            and event.reason() in self._INCIDENTAL_FOCUS
            and self.documents.currentRow() < 0
        ):
            QAbstractScrollArea.focusInEvent(self.documents, event)  # the view's focus-in minus the automatic choice
            return True
        if watched is self.text_view and event.type() in (
            QEvent.Type.ApplicationPaletteChange,
            QEvent.Type.PaletteChange,
            QEvent.Type.StyleChange,
        ):
            self._render_highlights()
            return False
        return super().eventFilter(watched, event)

    # --- analytic memos, linked evidence and quotation comments (Stage A8.3) -----------------------------------------

    def _restore_focus_widget(self, invoker: QWidget | None, *, require_project: bool = True) -> None:
        """Restore focus to ``invoker`` using ``OtherFocusReason`` (respecting A9.3c3.2 on ``documents``)."""
        if invoker is None or self._closing or (require_project and not self._project_open):
            return
        with contextlib.suppress(RuntimeError):
            if invoker.isVisible() and invoker.isEnabled() and invoker.focusPolicy() != Qt.FocusPolicy.NoFocus:
                invoker.setFocus(Qt.FocusReason.OtherFocusReason)

    def _run_modal_prompt[T](
        self,
        prompt: Callable[[], T],
        *,
        invoker: QWidget | None = None,
        require_project: bool = True,
    ) -> T:
        """Run one modal prompt and restore keyboard focus to ``invoker`` (or the active focus widget) afterwards."""
        target = invoker if invoker is not None else (QApplication.focusWidget() or self.focusWidget())
        try:
            return prompt()
        finally:
            self._restore_focus_widget(target, require_project=require_project)

    def _active_quotation_view(self) -> QuotationView | None:
        """The selected quotation in the active context: coded on tab 1, comparison on tab 4, document otherwise."""
        if not self._project_open or self._closing:
            return None
        if self.is_retrieval_tab_active():
            return self._coded.get(self._selected_id(self.coded_quotations) or "")
        if self.is_comparison_tab_active():
            return self.comparison_panel.selected_quotation()
        return self._quotations.get(self._selected_id(self.document_quotations) or "")

    def _clear_memos(self) -> None:
        self._memos_seq += 1
        self._memo_detail_seq += 1
        self._memo_evidence_seq += 1
        self._memo_link_options_seq += 1
        self._target_memos_seq += 1
        self._memos = ()
        self._memos_loaded_once = False
        self.memos_panel.clear_all()

    def _dismiss_memo_evidence_dialog(self) -> None:
        dialog = self._memo_evidence_dialog
        if dialog is None:
            return
        self._memo_evidence_dialog = None
        with contextlib.suppress(RuntimeError):
            dialog.dismiss()

    def _reload_memos(
        self,
        *,
        select: MemoId | None = None,
        load_selected: bool = False,
        keep_editor: bool = False,
    ) -> None:
        if not self._project_open or self._closing:
            return
        self._memos_seq += 1
        seq = self._memos_seq
        keep = select if select is not None else self.memos_panel.current_list_memo_id()
        self._submit(
            LoadMemos(),
            lambda value: self._memos_loaded(seq, keep, load_selected, keep_editor, value),
            lambda error: self._memos_load_failed(seq, error),
        )

    def _memos_loaded(
        self,
        seq: int,
        keep: MemoId | None,
        load_selected: bool,
        keep_editor: bool,
        value: object,
    ) -> bool:
        if seq != self._memos_seq or not self._project_open:
            return False
        assert isinstance(value, tuple)
        self._memos = value
        self._memos_loaded_once = True
        self.memos_panel.set_memos(value, select=keep)
        if keep_editor:
            return True
        selected_id = self.memos_panel.current_list_memo_id()
        if load_selected and selected_id is not None:
            self._load_memo_detail(selected_id)
        elif selected_id is None and self.memos_panel.mode == "loaded":
            self.memos_panel.clear_editor()
        return True

    def _memos_load_failed(self, seq: int, error: ErrorInfo) -> bool:
        if seq != self._memos_seq:
            return False
        self._show(
            "error" if error.category == "internal" or error.integrity else "refusal",
            messages.memo_error_text(error, error.reason, entity=error.entity, field=error.field),
        )
        return True

    def _load_memo_detail(self, memo_id: MemoId, *, after_load: Callable[[], None] | None = None) -> None:
        if not self._project_open or self._closing:
            return
        self._memo_detail_seq += 1
        seq = self._memo_detail_seq
        self._submit(
            LoadMemo(memo_id),
            lambda value: self._memo_detail_loaded(seq, memo_id, after_load, value),
            lambda error: self._memo_detail_failed(seq, error),
        )

    def _memo_detail_loaded(
        self,
        seq: int,
        memo_id: MemoId,
        after_load: Callable[[], None] | None,
        value: object,
    ) -> bool:
        if seq != self._memo_detail_seq or not self._project_open:
            return False
        assert isinstance(value, MemoDetail)
        if value.memo_id != memo_id:
            return False
        self.memos_panel.show_memo_detail(value)
        self._update_actions()
        if after_load is not None:
            after_load()
        return True

    def _memo_detail_failed(self, seq: int, error: ErrorInfo) -> bool:
        if seq != self._memo_detail_seq:
            return False
        self._show(
            "error" if error.category == "internal" or error.integrity else "refusal",
            messages.memo_error_text(error, error.reason, entity=error.entity, field=error.field),
        )
        if error.code == "REFERENCE_NOT_FOUND":
            self.memos_panel.clear_editor()
            self._reload_memos()
        return True

    def _refresh_open_memo_links(self) -> None:
        """If a saved memo is loaded and clean, refresh its resolved link labels (e.g. after code rename/recolor)."""
        detail = self.memos_panel.loaded_detail
        if (
            self._project_open
            and not self._closing
            and self.memos_panel.mode == "loaded"
            and detail is not None
            and not self.memos_panel.is_dirty()
        ):
            self._load_memo_detail(detail.memo_id)

    def _guard_unsaved_memo(
        self,
        continuation: Callable[[], None],
        *,
        on_cancel: Callable[[], None] | None = None,
        reload_before_continue: bool = False,
    ) -> None:
        """Guard unsaved memo edits with Save / Discard / Cancel; Cancel preserves typed edits untouched."""
        if not self._project_open or not self.memos_panel.is_dirty():
            continuation()
            return
        invoker = QApplication.focusWidget()
        choice = self.prompts.confirm_unsaved_memo(self)
        if choice == "cancel":
            if on_cancel is not None:
                on_cancel()
            self._restore_focus_widget(invoker)
            return
        if choice == "discard":
            self._discard_unsaved_memo_edits()
            continuation()
            return
        self._save_memo_and_then(
            continuation,
            on_failed=on_cancel,
            reload_before_continue=reload_before_continue,
        )

    def _discard_unsaved_memo_edits(self) -> None:
        if self.memos_panel.mode == "new":
            self.memos_panel.clear_editor()
        elif self.memos_panel.loaded_detail is not None:
            self.memos_panel.show_memo_detail(self.memos_panel.loaded_detail)
        self._update_actions()

    def _memo_list_selection_requested(self, memo_id: MemoId | None) -> None:
        if not self._project_open or self._closing:
            return
        current_loaded = self.memos_panel.loaded_detail.memo_id if self.memos_panel.loaded_detail is not None else None
        if self.memos_panel.mode == "loaded" and memo_id == current_loaded:
            return
        if self.memos_panel.is_dirty():
            restore_id = current_loaded if self.memos_panel.mode == "loaded" else None
            self.memos_panel.select_list_memo_silently(restore_id)

            def proceed() -> None:
                if memo_id is None:
                    self.memos_panel.clear_editor()
                else:
                    self.memos_panel.select_list_memo_silently(memo_id)
                    self._load_memo_detail(memo_id)

            self._guard_unsaved_memo(proceed, on_cancel=lambda: self.memos_panel.select_list_memo_silently(restore_id))
            return
        if memo_id is None:
            self.memos_panel.clear_editor()
            self._update_actions()
        else:
            self._load_memo_detail(memo_id)

    def new_memo(self) -> None:
        """Start drafting a new standalone project memo in central tab 2."""
        if not self._project_open or self._closing:
            return
        self.show_memos_tab()

        def start_draft() -> None:
            self.memos_panel.start_new_memo()
            self._update_actions()

        self._guard_unsaved_memo(start_draft)

    def save_memo(self) -> None:
        """Create or update the memo currently open in the Memos panel."""
        self._save_memo_and_then()

    def _save_memo_and_then(
        self,
        on_saved: Callable[[], None] | None = None,
        *,
        on_failed: Callable[[], None] | None = None,
        reload_before_continue: bool = False,
    ) -> None:
        if not self._project_open or self._closing:
            if on_failed is not None:
                on_failed()
            return
        if self.memos_panel.mode == "none":
            self._show("refusal", messages.MEMO_SELECT_FIRST)
            if on_failed is not None:
                on_failed()
            return
        validation_msg = self.memos_panel.validation_error()
        if validation_msg:
            self._show("refusal", validation_msg)
            if on_failed is not None:
                on_failed()
            return
        if not self._may_start_change():
            if on_failed is not None:
                on_failed()
            return
        title = self.memos_panel.title_text()
        body = self.memos_panel.body_text()
        if self.memos_panel.mode == "new":
            self._submit(
                CreateMemo(title, body),
                lambda value: self._memo_created(value, on_saved, reload_before_continue),
                lambda error: self._memo_write_failed(error, on_failed),
            )
            return
        detail = self.memos_panel.loaded_detail
        if detail is None:
            if on_failed is not None:
                on_failed()
            return
        if (title, body) == (detail.title, detail.body):
            self._show("info", messages.MEMO_UNCHANGED)
            if on_saved is not None:
                on_saved()
            return
        self._submit(
            EditMemo(detail, title, body),
            lambda value: self._memo_edited(value, on_saved, reload_before_continue),
            lambda error: self._memo_write_failed(error, on_failed, keep_editor_on_stale=True),
        )

    def _memo_created(
        self,
        value: object,
        on_saved: Callable[[], None] | None,
        reload_before_continue: bool,
    ) -> None:
        memo_id = MemoId(str(value))
        self._show("info", messages.MEMO_CREATED)
        if on_saved is not None and not reload_before_continue:
            self.memos_panel.clear_editor()
            self._reload_memos(select=memo_id)
            on_saved()
            return
        self._reload_memos(select=memo_id)
        self._load_memo_detail(memo_id, after_load=on_saved)

    def _memo_edited(
        self,
        value: object,
        on_saved: Callable[[], None] | None,
        reload_before_continue: bool,
    ) -> None:
        assert isinstance(value, MemoChange)
        self._show("info", messages.MEMO_SAVED if value.changed else messages.MEMO_UNCHANGED)
        if on_saved is not None and not reload_before_continue:
            self._discard_unsaved_memo_edits()
            self._reload_memos(select=value.memo_id)
            on_saved()
            return
        self._reload_memos(select=value.memo_id)
        self._load_memo_detail(value.memo_id, after_load=on_saved)

    def _memo_write_failed(
        self,
        error: ErrorInfo,
        on_failed: Callable[[], None] | None = None,
        *,
        keep_editor_on_stale: bool = False,
    ) -> None:
        self._show(
            "error" if error.category == "internal" or error.integrity else "refusal",
            messages.memo_error_text(error, error.reason, entity=error.entity, field=error.field),
        )
        if error.code == "REFERENCE_NOT_FOUND":
            self._reload_memos(keep_editor=keep_editor_on_stale)
            if not keep_editor_on_stale and self.memos_panel.loaded_detail is not None:
                self._load_memo_detail(self.memos_panel.loaded_detail.memo_id)
        if on_failed is not None:
            on_failed()

    def reload_current_memo(self) -> None:
        """Discard unsaved edits (guarded) and reload the current memo from SQLite."""
        if not self._project_open or self._closing:
            return
        if self.memos_panel.mode == "new":
            self._guard_unsaved_memo(lambda: self._show("info", messages.MEMO_DISCARDED))
            return
        detail = self.memos_panel.loaded_detail
        if detail is None:
            return

        def do_reload() -> None:
            self._load_memo_detail(detail.memo_id, after_load=lambda: self._show("info", messages.MEMO_RELOADED))

        self._guard_unsaved_memo(do_reload, reload_before_continue=False)

    def delete_memo(self) -> None:
        """Delete the currently loaded memo after confirmation showing linked target count."""
        if not self._may_start_change() or not self._project_open:
            return
        detail = self.memos_panel.loaded_detail
        if self.memos_panel.mode != "loaded" or detail is None:
            self._show("refusal", messages.MEMO_SELECT_FIRST)
            return
        invoker = QApplication.focusWidget()
        confirmed = self.prompts.confirm_memo_action(
            self,
            messages.MEMO_DELETE.rstrip("\u2026"),
            messages.memo_delete_confirmation(detail.title, len(detail.links)),
            messages.MEMO_DELETE_ACCEPT,
        )
        self._restore_focus_widget(invoker)
        if not confirmed or self._closing or not self._project_open:
            return
        self._submit(DeleteMemo(detail), self._memo_deleted, self._memo_write_failed)

    def _memo_deleted(self, value: object) -> None:
        assert isinstance(value, MemoDeletion)
        self._show("info", messages.memo_deleted_text(value.removed_links))
        had_other = self.memos_panel.memo_list.count() > 1
        self.memos_panel.clear_editor()
        self._reload_memos()
        if self.is_memos_tab_active():
            preferred = self.memos_panel.memo_list if had_other else self.memos_panel.new_button
            self._focus_deletion_fallback(preferred, self.memos_panel.new_button)

    def link_current_memo(self) -> None:
        """Open the target selector to link an existing document, code or quotation to the current memo."""
        if not self._project_open or self._closing:
            return
        if self.memos_panel.mode == "new":
            self._show("refusal", messages.MEMO_MUST_SAVE_NEW_TO_LINK)
            return
        if self.memos_panel.mode != "loaded" or self.memos_panel.loaded_detail is None:
            self._show("refusal", messages.MEMO_SELECT_FIRST)
            return
        self._guard_unsaved_memo(self._request_memo_link_options, reload_before_continue=True)

    def _request_memo_link_options(self) -> None:
        detail = self.memos_panel.loaded_detail
        if not self._project_open or self._closing or detail is None:
            return
        self._memo_link_options_seq += 1
        seq = self._memo_link_options_seq
        generation = self._generation
        memo_id = detail.memo_id
        already_linked = frozenset(link.target for link in detail.links)
        self._submit(
            LoadMemoLinkOptions(),
            lambda value: self._memo_link_options_loaded(seq, generation, memo_id, already_linked, value),
            lambda error: self._memo_link_options_failed(seq, generation, error),
        )

    def _memo_link_options_loaded(
        self,
        seq: int,
        generation: int,
        memo_id: MemoId,
        already_linked: frozenset[MemoTarget],
        value: object,
    ) -> bool:
        if seq != self._memo_link_options_seq or generation != self._generation or not self._project_open:
            return False
        assert isinstance(value, MemoLinkOptions)
        invoker = QApplication.focusWidget()
        target = self.prompts.choose_memo_link(self, value, already_linked)
        self._restore_focus_widget(invoker)
        if target is None or self._closing or not self._project_open or generation != self._generation:
            return True
        if not self._may_start_change():
            return True
        self._submit(
            LinkMemo(memo_id, target),
            self._memo_linked,
            lambda error: self._memo_write_failed(error, keep_editor_on_stale=self.memos_panel.is_dirty()),
        )
        return True

    def _memo_link_options_failed(self, seq: int, generation: int, error: ErrorInfo) -> bool:
        if seq != self._memo_link_options_seq or generation != self._generation:
            return False
        self._show(
            "error" if error.category == "internal" or error.integrity else "refusal",
            messages.memo_error_text(error, error.reason, entity=error.entity, field=error.field),
        )
        return True

    def _memo_linked(self, value: object) -> None:
        assert isinstance(value, MemoLinkResult)
        self._show("info", messages.MEMO_LINKED)
        self._reload_memos(select=value.memo_id, keep_editor=True)
        detail = self.memos_panel.loaded_detail
        if detail is not None and detail.memo_id == value.memo_id and not self.memos_panel.is_dirty():
            self._load_memo_detail(value.memo_id)

    def unlink_selected_memo_evidence(self) -> None:
        """Confirm and remove the selected link from the current memo, preserving memo and target."""
        if not self._project_open or self._closing:
            return
        detail = self.memos_panel.loaded_detail
        link = self.memos_panel.selected_link()
        if self.memos_panel.mode != "loaded" or detail is None:
            self._show("refusal", messages.MEMO_SELECT_FIRST)
            return
        if link is None:
            self._show("refusal", messages.MEMO_SELECT_LINK_FIRST)
            return
        target = link.target
        target_label = self._memo_link_caption(link)

        def proceed() -> None:
            if not self._may_start_change() or not self._project_open:
                return
            invoker = QApplication.focusWidget()
            confirmed = self.prompts.confirm_memo_action(
                self,
                messages.MEMO_UNLINK,
                messages.memo_unlink_confirmation(target.kind, target_label),
                messages.MEMO_UNLINK_ACCEPT,
            )
            self._restore_focus_widget(invoker)
            if not confirmed or self._closing or not self._project_open:
                return
            self._submit(UnlinkMemo(detail.memo_id, target), self._memo_unlinked, self._memo_write_failed)

        self._guard_unsaved_memo(proceed, reload_before_continue=True)

    @staticmethod
    def _memo_link_caption(link: MemoLinkView) -> str:
        if isinstance(link, DocumentMemoLink):
            return link.document_name
        if isinstance(link, CodeMemoLink):
            return link.code_name
        assert isinstance(link, QuotationMemoLink)
        return f"{link.document_name} [{link.anchor.start}\u2013{link.anchor.end}]"

    def _memo_unlinked(self, value: object) -> None:
        assert isinstance(value, MemoUnlinkResult)
        self._show("info", messages.MEMO_UNLINKED)
        self._reload_memos(select=value.memo_id, keep_editor=True)
        detail = self.memos_panel.loaded_detail
        if detail is not None and detail.memo_id == value.memo_id and not self.memos_panel.is_dirty():
            self._load_memo_detail(value.memo_id)

    def open_selected_memo_evidence(self) -> None:
        """Resolve the selected linked evidence by ID via ``resolve_memo_evidence`` and navigate or open context."""
        if not self._project_open or self._closing:
            return
        detail = self.memos_panel.loaded_detail
        link = self.memos_panel.selected_link()
        if detail is None or link is None:
            self._show("refusal", messages.MEMO_SELECT_LINK_FIRST)
            return
        self._memo_evidence_seq += 1
        seq = self._memo_evidence_seq
        generation = self._generation
        invoker = QApplication.focusWidget()
        self._submit(
            ResolveMemoEvidence(detail.memo_id, link.target),
            lambda value: self._memo_evidence_resolved(seq, generation, invoker, value),
            lambda error: self._memo_evidence_failed(seq, generation, error),
        )

    def _memo_evidence_resolved(self, seq: int, generation: int, invoker: QWidget | None, value: object) -> bool:
        if seq != self._memo_evidence_seq or generation != self._generation or not self._project_open:
            return False
        if isinstance(value, DocumentEvidence):
            row = next(
                (r for r in range(self.documents.count()) if self.documents.item(r).data(ID_ROLE) == value.document_id),
                None,
            )
            if row is None:
                self._show("refusal", messages.DOCUMENT_NOT_LISTED)
                return True
            self.show_document_tab()
            if self.documents.currentRow() != row:
                self.documents.setCurrentRow(row)
            else:
                binding = self._binding
                if binding is None or binding.document_id != value.document_id:
                    self._document_selected(self.documents.item(row), None)
                else:
                    self.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
            return True
        if isinstance(value, CodeEvidence):
            if self.codes.reveal_code(value.code_id):
                self.codes.setFocus(Qt.FocusReason.OtherFocusReason)
            else:
                self._reload_codes(select=value.code_id)
                self._show("info", messages.MEMO_CODE_NOT_FOUND)
            return True
        if isinstance(value, QuotationEvidence):
            if value.can_jump_to_document:
                self._navigate(value.context.document_id, value.context.quotation_id)
                return True
            # Historical revision: show verified context in ContextDialog with zero re-anchoring and no jump.
            self._dismiss_memo_evidence_dialog()
            self._show("info", messages.MEMO_EVIDENCE_HISTORICAL_NOTE)
            dialog = ContextDialog(self, value.context, value.document_name, can_navigate=False)
            self._memo_evidence_dialog = dialog
            try:
                dialog.exec()
            finally:
                self._memo_evidence_dialog = None
            dialog.deleteLater()
            self._restore_focus_widget(invoker)
            return True
        return False

    def _memo_evidence_failed(self, seq: int, generation: int, error: ErrorInfo) -> bool:
        if seq != self._memo_evidence_seq or generation != self._generation:
            return False
        self._show(
            "error" if error.category == "internal" or error.integrity else "refusal",
            messages.memo_error_text(error, error.reason, entity=error.entity, field=error.field),
        )
        if error.code == "REFERENCE_NOT_FOUND":
            self._reload_memos(keep_editor=self.memos_panel.is_dirty())
            detail = self.memos_panel.loaded_detail
            if detail is not None and not self.memos_panel.is_dirty():
                self._load_memo_detail(detail.memo_id)
        return True

    # --- bidirectional contextual memos access (documents, codes, quotations) ----------------------------------------

    def open_document_memos(self) -> None:
        if not self._project_open or self._closing:
            return
        document_id = self._selected_document_id()
        if document_id is None:
            self._show("refusal", messages.SELECTION["no_document"])
            return
        name = self._document_names.get(document_id, "")
        self._open_target_memos(MemoTarget.document(document_id), f"Documento: {name}")

    def open_code_memos(self) -> None:
        if not self._project_open or self._closing:
            return
        code = self.codes.current_node()
        if code is None:
            self._show("refusal", messages.SELECTION["no_code"])
            return
        self._open_target_memos(MemoTarget.code(code.code_id), f"C\u00f3digo: {code.name}")

    def open_quotation_memos(self) -> None:
        if not self._project_open or self._closing:
            return
        view = self._active_quotation_view()
        if view is None:
            msg = messages.NO_CODED_QUOTATION if self.is_retrieval_tab_active() else messages.SELECTION["no_quotation"]
            self._show("refusal", msg)
            return
        doc_name = self._document_names.get(view.document_id, "")
        self._open_target_memos(MemoTarget.quotation(view.quotation_id), f"Cita: {doc_name} {_preview(view)}")

    def _open_target_memos(self, target: MemoTarget, caption: str) -> None:
        if not self._memos_loaded_once:
            self._reload_memos()
        self._target_memos_seq += 1
        seq = self._target_memos_seq
        generation = self._generation
        invoker = QApplication.focusWidget()
        self._submit(
            LoadMemosForTarget(target),
            lambda value: self._target_memos_loaded(seq, generation, target, caption, invoker, value),
            lambda error: self._target_memos_failed(seq, generation, error),
        )

    def _target_memos_loaded(
        self,
        seq: int,
        generation: int,
        target: MemoTarget,
        caption: str,
        invoker: QWidget | None,
        value: object,
    ) -> bool:
        if seq != self._target_memos_seq or generation != self._generation or not self._project_open:
            return False
        assert isinstance(value, tuple)
        action = self.prompts.show_target_memos(self, caption, value, self._memos)
        if action is None or self._closing or not self._project_open or generation != self._generation:
            self._restore_focus_widget(invoker)
            return True
        if action.kind == "open" and action.memo_id is not None:
            target_memo_id = action.memo_id

            def open_it() -> None:
                self.show_memos_tab()
                self.memos_panel.select_list_memo_silently(target_memo_id)
                self._load_memo_detail(target_memo_id, after_load=self.memos_panel.focus_default)

            self._guard_unsaved_memo(open_it)
            return True
        self._restore_focus_widget(invoker)
        if action.kind == "link" and action.memo_id is not None:
            if not self._may_start_change():
                return True
            self._submit(
                LinkMemo(action.memo_id, target),
                self._memo_linked,
                lambda error: self._memo_write_failed(error, keep_editor_on_stale=self.memos_panel.is_dirty()),
            )
            return True
        if action.kind == "create":
            if not self._may_start_change():
                return True

            def do_create() -> None:
                self._submit(
                    CreateMemo(action.title, action.body, initial_link=target),
                    self._linked_memo_created,
                    lambda error: self._memo_write_failed(error, keep_editor_on_stale=self.memos_panel.is_dirty()),
                )

            self._guard_unsaved_memo(do_create)
            return True
        return True

    def _linked_memo_created(self, value: object) -> None:
        memo_id = MemoId(str(value))
        self._show("info", messages.MEMO_CREATED_LINKED)
        self.show_memos_tab()
        self._reload_memos(select=memo_id)
        self._load_memo_detail(memo_id, after_load=self.memos_panel.focus_default)

    def _target_memos_failed(self, seq: int, generation: int, error: ErrorInfo) -> bool:
        if seq != self._target_memos_seq or generation != self._generation:
            return False
        self._show(
            "error" if error.category == "internal" or error.integrity else "refusal",
            messages.memo_error_text(error, error.reason, entity=error.entity, field=error.field),
        )
        return True

    # --- differentiated quotation comment dialog ("Comentario de la cita"; UX_WORKFLOWS §4) --------------------------

    def edit_quotation_comment(self) -> None:
        """Open the modal "Comentario de la cita" dialog for the active quotation and save via ``SessionWorker``."""
        if not self._may_start_change() or not self._project_open:
            return
        view = self._active_quotation_view()
        if view is None:
            self._show(
                "refusal",
                messages.NO_CODED_QUOTATION if self.is_retrieval_tab_active() else messages.SELECTION["no_quotation"],
            )
            return
        invoker = QApplication.focusWidget()
        generation = self._generation
        updated = self.prompts.edit_quotation_comment(self, view)
        self._restore_focus_widget(invoker)
        if updated is None or self._closing or not self._project_open or generation != self._generation:
            return
        if updated == view.comment:
            self._show("info", messages.QUOTATION_COMMENT_UNCHANGED)
            return
        if not self._may_start_change():
            return
        self._submit(
            EditQuotationComment(view, updated),
            lambda value: self._quotation_comment_saved(value, view, updated),
            lambda error: self._quotation_comment_failed(error, view),
        )

    def _quotation_comment_saved(self, value: object, view: QuotationView, new_comment: str) -> None:
        assert isinstance(value, QuotationCommentChange)
        if not value.changed:
            self._show("info", messages.QUOTATION_COMMENT_UNCHANGED)
            return
        banner_msg = messages.QUOTATION_COMMENT_CLEARED if new_comment == "" else messages.QUOTATION_COMMENT_SAVED
        self._show("info", banner_msg)
        self._refresh_codings(view.document_id, view.quotation_id)

    def _quotation_comment_failed(self, error: ErrorInfo, view: QuotationView) -> None:
        self._show(
            "error" if error.category == "internal" else "refusal",
            messages.quotation_comment_error_text(error, error.reason, entity=error.entity, field=error.field),
        )
        if self._project_open and not self._closing and error.code == "REFERENCE_NOT_FOUND":
            self._refresh_codings(view.document_id, view.quotation_id)

    # --- full-corpus search, KWIC, scope filter and jump-to-offset (Stage A10.3) ------------------------------------

    def _reset_search(self, *, project_open: bool) -> None:
        """Reset all search state and invalidate any in-flight search or scope-options replies."""
        self._search_seq += 1
        self._search_options_seq += 1
        self._search_criteria = EMPTY_RETRIEVAL_FILTER
        self._search_results = None
        self._search_shown = None
        self._search_loaded_hits = []
        self._search_active_query = None
        self._search_active_criteria = EMPTY_RETRIEVAL_FILTER
        self._search_options = None
        self._search_scope_dialog_open = False
        self._search_scope_dialog_wanted = False
        self._search_highlight = None
        self._range_target = None
        self.search_panel.reset(project_open=project_open)

    def _sync_search_scope_ui(self) -> None:
        criteria = self._search_criteria
        active = not criteria.is_empty
        summary = (
            messages.search_scope_summary_text(
                len(criteria.document_ids), len(criteria.documents.group_ids), len(criteria.documents.conditions)
            )
            if active
            else ""
        )
        self.search_panel.set_scope_active(active, summary)

    def run_search(self) -> None:
        """Validate the current search inputs inline and submit ``LoadSearchResults`` off the GUI thread."""
        if self._closing or not self._project_open:
            return
        raw_text, ignore_case, ignore_diacritics, whole_word = self.search_panel.current_query_spec()
        try:
            query = SearchQuery(
                raw_text,
                ignore_case=ignore_case,
                ignore_diacritics=ignore_diacritics,
                whole_word=whole_word,
            )
            fold_query_text(query.text, ignore_case=query.ignore_case, ignore_diacritics=query.ignore_diacritics)
        except ValidationError as exc:
            reason = str(exc.detail.get("reason", ""))
            msg = messages.search_query_reason_text(reason)
            self._search_seq += 1
            self._search_results = None
            self._search_shown = None
            self._search_loaded_hits = []
            self._search_active_query = None
            self.search_panel.show_error(msg)
            self._show("refusal", msg)
            self._update_actions()
            return
        self._submit_search(query, self._search_criteria, offset=0, append=False)

    def load_more_search_results(self) -> None:
        """Fetch the next page of KWIC hits for the active search query and append them under ``_search_seq``."""
        if self._closing or not self._project_open:
            return
        if self._search_results is None or not self._search_results.truncated or self._search_active_query is None:
            return
        self._submit_search(
            self._search_active_query,
            self._search_active_criteria,
            offset=len(self._search_loaded_hits),
            append=True,
        )

    def _submit_search(self, query: SearchQuery, criteria: RetrievalFilter, *, offset: int, append: bool) -> None:
        self._search_seq += 1
        seq = self._search_seq
        generation = self._generation
        self._search_active_query = query
        self._search_active_criteria = criteria
        if not append:
            self._search_results = None
            self._search_shown = None
            self._search_loaded_hits = []
        self.search_panel.show_loading(append=append)
        self._update_actions()
        self._submit(
            LoadSearchResults(query, criteria, limit=DEFAULT_SEARCH_LIMIT, offset=offset),
            lambda value: self._search_loaded(seq, generation, query, criteria, offset, append, value),
            lambda error: self._search_failed(seq, generation, append, error),
        )

    def _search_loaded(
        self,
        seq: int,
        generation: int,
        query: SearchQuery,
        criteria: RetrievalFilter,
        offset: int,
        append: bool,
        value: object,
    ) -> bool:
        if seq != self._search_seq or generation != self._generation or not self._project_open or self._closing:
            return False
        assert isinstance(value, SearchResults)
        if value.query != query or value.criteria != criteria or value.offset != offset:
            return False
        self._search_results = value
        self._search_shown = shown_search(value)
        if append:
            self._search_loaded_hits.extend(value.hits)
        else:
            self._search_loaded_hits = list(value.hits)
        self.search_panel.show_results(value, append=append)
        self._update_actions()
        return True

    def _search_failed(self, seq: int, generation: int, append: bool, error: ErrorInfo) -> bool:
        if seq != self._search_seq or generation != self._generation or not self._project_open or self._closing:
            return False
        msg = messages.search_error_text(error, error.reason, entity=error.entity, field=error.field)
        if not append:
            self._search_results = None
            self._search_shown = None
            self._search_loaded_hits = []
        self.search_panel.show_error(msg, keep_results=append)
        self._show("error" if error.category == "internal" or error.integrity else "refusal", msg)
        self._update_actions()
        return True

    def clear_search(self) -> None:
        """Clear the query text and results, invalidating any in-flight search request."""
        if self._closing or not self._project_open:
            return
        self._search_seq += 1
        self._search_results = None
        self._search_shown = None
        self._search_loaded_hits = []
        self._search_active_query = None
        self.search_panel.clear_results()
        self.search_panel.focus_query()
        self._update_actions()

    def open_search_scope_dialog(self) -> None:
        """Load fresh ``RetrievalFilterOptions`` and open ``RetrievalFilterDialog`` for the search scope."""
        if self._closing or not self._project_open or self._search_scope_dialog_open:
            return
        invoker = QApplication.focusWidget()
        self._search_scope_dialog_wanted = True
        self._request_search_options(invoker)

    def clear_search_scope(self) -> None:
        """Remove the session-only search scope filter without touching other panels' filters."""
        if self._closing or not self._project_open or self._search_criteria.is_empty:
            return
        self._search_options_seq += 1
        self._search_criteria = EMPTY_RETRIEVAL_FILTER
        self._sync_search_scope_ui()
        if self._search_active_query is not None:
            self._submit_search(self._search_active_query, self._search_criteria, offset=0, append=False)
        else:
            self._update_actions()

    def _search_inputs_changed(self) -> None:
        """Refresh active unfiltered results or reconcile an active search scope after metadata mutations."""
        self._search_options = None
        if not self._project_open or self._closing:
            return
        if self._search_criteria.is_empty:
            if self._search_active_query is not None:
                self._search_shown = None
                self._update_actions()
                if not self._search_scope_dialog_wanted and not self._search_scope_dialog_open:
                    self._submit_search(self._search_active_query, self._search_criteria, offset=0, append=False)
            if not self._search_scope_dialog_wanted:
                return
        else:
            self._search_shown = None
            self._update_actions()
        if not self._search_scope_dialog_open:
            self._request_search_options(None)

    def _request_search_options(self, invoker: QWidget | None) -> None:
        self._search_options_seq += 1
        seq = self._search_options_seq
        generation = self._generation
        self._submit(
            LoadRetrievalFilterOptions(),
            lambda value: self._search_options_loaded(seq, generation, invoker, value),
            lambda error: self._search_options_failed(seq, generation, error),
        )

    def _search_options_loaded(self, seq: int, generation: int, invoker: QWidget | None, value: object) -> bool:
        if seq != self._search_options_seq or generation != self._generation or not self._project_open or self._closing:
            return False
        assert isinstance(value, RetrievalFilterOptions)
        self._search_options = value
        reconciled = False
        if not self._search_criteria.is_empty:
            pruned = self._search_criteria.restricted_to(
                value.document_ids, value.filters.group_ids, value.filters.attribute_ids
            )
            if pruned != self._search_criteria:
                self._search_criteria = pruned
                self._sync_search_scope_ui()
                notice = (
                    messages.SEARCH_SCOPE_RECONCILED_EMPTIED
                    if pruned.is_empty
                    else messages.SEARCH_SCOPE_RECONCILED_UPDATED
                )
                current = self.banner.text() if self.banner_kind in ("info", "none") else ""
                self._show("info", f"{current} {notice}".strip())
                reconciled = True
        if self._search_scope_dialog_wanted:
            self._search_scope_dialog_wanted = False
            self._choose_search_scope(value, invoker)
            return True
        if self._search_active_query is not None and (reconciled or not self._search_criteria.is_empty):
            self._submit_search(self._search_active_query, self._search_criteria, offset=0, append=False)
        return True

    def _search_options_failed(self, seq: int, generation: int, error: ErrorInfo) -> bool:
        if seq != self._search_options_seq or generation != self._generation:
            return False
        self._search_scope_dialog_wanted = False
        self._show(
            "error" if error.category == "internal" or error.integrity else "refusal",
            messages.search_error_text(error, error.reason, entity=error.entity, field=error.field),
        )
        return True

    def _choose_search_scope(self, options: RetrievalFilterOptions, invoker: QWidget | None) -> None:
        generation = self._generation
        target_focus = invoker if invoker is not None else self.search_panel.scope_button
        self._search_scope_dialog_open = True
        try:
            chosen = self.prompts.choose_retrieval_filter(self, options, self._search_criteria)
        finally:
            self._search_scope_dialog_open = False
        self._restore_focus_widget(target_focus)
        if self._closing or not self._project_open or generation != self._generation:
            return
        if chosen is None:
            if self._search_options is not options and not self._search_criteria.is_empty:
                self._request_search_options(None)
            return
        if chosen != self._search_criteria:
            self._search_criteria = chosen
            self._sync_search_scope_ui()
            if self._search_options is not options and not chosen.is_empty:
                self._search_shown = None
                self._update_actions()
                self._request_search_options(None)
            elif self._search_active_query is not None:
                self._submit_search(self._search_active_query, self._search_criteria, offset=0, append=False)
            else:
                self._update_actions()

    def _navigate_to_search_hit(self, hit: object) -> None:
        """Jump from a KWIC ``SearchHit`` to its exact verified ``CpRange`` in the Documento tab."""
        if self._closing or not self._project_open or not isinstance(hit, SearchHit):
            return
        row = next(
            (r for r in range(self.documents.count()) if self.documents.item(r).data(ID_ROLE) == hit.document_id),
            None,
        )
        if row is None:
            self._show("refusal", messages.DOCUMENT_NOT_LISTED)
            return
        self._target = None
        self._range_target = (hit.document_id, hit.anchor)
        self.show_document_tab()
        if self.documents.currentRow() != row:
            self.documents.setCurrentRow(row)
            return
        binding = self._binding
        if binding is not None and binding.document_id == hit.document_id and binding.is_current(self.text_view):
            self._apply_range_target()
        elif self._document_request is None or self._document_request not in self._pending:
            self._document_selected(self.documents.item(row), None)

    def _apply_range_target(self) -> None:
        """Verify and select ``self._range_target`` in ``self.text_view`` (fail-closed on any revision mismatch)."""
        target, binding = self._range_target, self._binding
        if target is None or binding is None or binding.document_id != target[0]:
            return
        self._range_target = None
        document_id, anchor = target
        if (
            not binding.faithful
            or not binding.is_current(self.text_view)
            or binding.revision_id != anchor.revision_id
            or binding.text_sha256 != anchor.text_sha256
            or self.text_view.document().characterCount() - 1 != binding.position_map.u16_length
        ):
            self._search_highlight = None
            self._render_highlights()
            self._show("warning", messages.SEARCH_HIT_STALE)
            return
        try:
            shown = binding.position_map.range_to_u16(anchor)
        except PositionError, InvalidRangeError:
            self._search_highlight = None
            self._render_highlights()
            self._show("warning", messages.SEARCH_HIT_STALE)
            return
        cursor = self.text_view.textCursor()
        cursor.setPosition(shown.end)
        self.text_view.setTextCursor(cursor)
        self.text_view.ensureCursorVisible()
        cursor.setPosition(shown.start)
        self.text_view.setTextCursor(cursor)
        self.text_view.ensureCursorVisible()
        cursor.setPosition(shown.start)
        cursor.setPosition(shown.end, QTextCursor.MoveMode.KeepAnchor)
        self.text_view.setTextCursor(cursor)
        self._search_highlight = (document_id, anchor)
        self._render_highlights()
        self.text_view.setFocus(Qt.FocusReason.OtherFocusReason)

    # --- comparative retrieval (Stage A11.3) ------------------------------------------------------------------------

    def _reset_comparison(self, *, project_open: bool) -> None:
        """Reset comparative retrieval state, options and panel without issuing any worker request."""
        self._dismiss_comparison_context_dialog()
        self._comparison_seq += 1
        self._comparison_options_seq += 1
        self._comparison_context_seq += 1
        self._comparison_query = None
        self._comparison_result = None
        self._comparison_shown = None
        self._comparison_options = None
        self._comparison_dialog_open = False
        self._comparison_dialog_wanted = False
        self._comparison_preselect_code = None
        self.comparison_panel.reset(project_open=project_open)

    def _dismiss_comparison_context_dialog(self) -> None:
        dialog = self._comparison_context_dialog
        if dialog is None:
            return
        self._comparison_context_dialog = None
        with contextlib.suppress(RuntimeError):
            dialog.dismiss()

    def _code_nodes_snapshot(self) -> tuple[CodeNode, ...]:
        nodes: list[CodeNode] = []
        for code_id in self.codes.code_ids():
            node = self.codes.node(code_id)
            if node is not None:
                nodes.append(node)
        return tuple(nodes)

    def compare_selected_code(self) -> None:
        """Open ComparisonDialog preselected to the currently highlighted code in the codebook tree."""
        if self._closing or not self._project_open:
            return
        code = self.codes.current_node()
        if code is None:
            self._show("refusal", messages.SELECTION["no_code"])
            return
        self.open_comparison_dialog(preselected_code_id=code.code_id)

    def open_comparison_dialog(self, *, preselected_code_id: CodeId | None = None) -> None:
        """Load fresh group/attribute options lazily and open ComparisonDialog (zero startup overhead)."""
        if self._closing or not self._project_open or self._comparison_dialog_open:
            return
        if self.codes.code_count() == 0:
            self._show("refusal", messages.COMPARISON_NO_CODES_TO_COMPARE)
            return
        invoker = QApplication.focusWidget()
        self._comparison_dialog_wanted = True
        self._comparison_preselect_code = preselected_code_id
        self._request_comparison_options(invoker)

    def clear_comparison(self) -> None:
        """Clear the active comparative retrieval and invalidate any in-flight comparative query."""
        if self._closing or not self._project_open:
            return
        self._dismiss_comparison_context_dialog()
        self._comparison_seq += 1
        self._comparison_context_seq += 1
        self._comparison_query = None
        self._comparison_result = None
        self._comparison_shown = None
        self.comparison_panel.clear_comparison()
        self._update_actions()

    def _clear_comparison_invalid(self, notice: str) -> None:
        """Clear an invalidated comparison cleanly without ever falling back to unfiltered retrieval."""
        self._dismiss_comparison_context_dialog()
        self._comparison_seq += 1
        self._comparison_context_seq += 1
        self._comparison_query = None
        self._comparison_result = None
        self._comparison_shown = None
        self.comparison_panel.clear_comparison(notice=notice)
        current = self.banner.text() if self.banner_kind in ("info", "none") else ""
        self._show("info", f"{current} {notice}".strip())
        self._update_actions()

    def _comparison_inputs_changed(self) -> None:
        """Reconcile an active comparison after document/group/attribute changes (zero work when inactive)."""
        self._comparison_options = None
        if not self._project_open or self._closing:
            return
        if self._comparison_query is None and not self._comparison_dialog_wanted:
            return
        if self._comparison_query is not None:
            self._comparison_shown = None
            self._update_actions()
        if not self._comparison_dialog_open:
            self._request_comparison_options(None)

    def _comparison_codes_changed(self) -> None:
        """Reconcile an active comparison after codebook updates (clear if target code vanished; else refresh)."""
        query = self._comparison_query
        if query is None or not self._project_open or self._closing:
            return
        if self.codes.node(query.code_id) is None:
            self._clear_comparison_invalid(messages.COMPARISON_CLEARED_INVALID)
            return
        self._submit_comparison(query)

    def _comparison_codes_failed(self) -> None:
        if self._comparison_query is not None and self._project_open and not self._closing:
            self._clear_comparison_invalid(messages.COMPARISON_CLEARED_INVALID)

    def _comparison_codings_changed(self) -> None:
        query = self._comparison_query
        if query is not None and self._project_open and not self._closing:
            self._submit_comparison(query)

    def _request_comparison_options(self, invoker: QWidget | None) -> None:
        self._comparison_options_seq += 1
        seq = self._comparison_options_seq
        generation = self._generation
        self._submit(
            LoadFilterOptions(),
            lambda value: self._comparison_options_loaded(seq, generation, invoker, value),
            lambda error: self._comparison_options_failed(seq, generation, error),
        )

    def _comparison_options_loaded(self, seq: int, generation: int, invoker: QWidget | None, value: object) -> bool:
        if (
            seq != self._comparison_options_seq
            or generation != self._generation
            or not self._project_open
            or self._closing
        ):
            return False
        assert isinstance(value, DocumentFilterOptions)
        self._comparison_options = value
        if self._comparison_dialog_wanted:
            self._comparison_dialog_wanted = False
            preselect = self._comparison_preselect_code
            self._comparison_preselect_code = None
            self._choose_comparison(value, preselect, invoker)
            return True
        if self._comparison_query is not None:
            self._reconcile_comparison_query(value)
        return True

    def _comparison_options_failed(self, seq: int, generation: int, error: ErrorInfo) -> bool:
        if seq != self._comparison_options_seq or generation != self._generation:
            return False
        self._comparison_dialog_wanted = False
        self._comparison_preselect_code = None
        msg = messages.comparison_error_text(error, error.reason, entity=error.entity, field=error.field)
        if self._comparison_query is not None:
            self._dismiss_comparison_context_dialog()
            self._comparison_result = None
            self._comparison_shown = None
            self.comparison_panel.show_error(msg)
            self._update_actions()
        self._show("error" if error.category == "internal" or error.integrity else "refusal", msg)
        return True

    def _choose_comparison(
        self, options: DocumentFilterOptions, preselected_code_id: CodeId | None, invoker: QWidget | None
    ) -> None:
        generation = self._generation
        target_focus = invoker if invoker is not None else self.comparison_panel.configure_button
        codes_snapshot = self._code_nodes_snapshot()
        self._comparison_dialog_open = True
        try:
            chosen = self.prompts.configure_comparison(
                self, codes_snapshot, options, self._comparison_query, preselected_code_id
            )
        finally:
            self._comparison_dialog_open = False
        if self._closing or not self._project_open or generation != self._generation:
            return
        if chosen is None:
            self._restore_focus_widget(target_focus)
            if self._comparison_options is not options and self._comparison_query is not None:
                self._request_comparison_options(None)
            return
        self._comparison_query = chosen
        self.show_comparison_tab()
        if self._comparison_options is not options:
            self._request_comparison_options(None)
        else:
            self._submit_comparison(chosen)

    def _reconcile_comparison_query(self, options: DocumentFilterOptions) -> None:
        """Reconcile active ComparativeQuery against fresh options; clear cleanly if invalid (never unfiltered)."""
        query = self._comparison_query
        if query is None:
            return
        if self.codes.node(query.code_id) is None:
            self._clear_comparison_invalid(messages.COMPARISON_CLEARED_INVALID)
            return
        if isinstance(query.axis, GroupComparison):
            narrowed = query.restricted_to_groups(options.group_ids)
            if narrowed is None:
                self._clear_comparison_invalid(messages.COMPARISON_RECONCILED_CLEARED)
                return
            if narrowed != query:
                self._comparison_query = narrowed
                current = self.banner.text() if self.banner_kind in ("info", "none") else ""
                self._show("info", f"{current} {messages.COMPARISON_RECONCILED_UPDATED}".strip())
                query = narrowed
            self._submit_comparison(query)
            return
        assert isinstance(query.axis, AttributeComparison)
        if not any(query.references_attribute(attr.attribute_id) for attr in options.attributes):
            self._clear_comparison_invalid(messages.COMPARISON_CLEARED_INVALID)
            return
        types = {attr.attribute_id: attr.value_type for attr in options.attributes}
        try:
            check_comparative_values(query, types)
        except ValidationError:
            self._clear_comparison_invalid(messages.COMPARISON_CLEARED_INVALID)
            return
        self._submit_comparison(query)

    def _submit_comparison(self, query: ComparativeQuery) -> None:
        self._dismiss_comparison_context_dialog()
        self._comparison_seq += 1
        seq = self._comparison_seq
        generation = self._generation
        self._comparison_query = query
        self._comparison_result = None
        self._comparison_shown = None
        self.comparison_panel.show_loading()
        self._update_actions()
        self._submit(
            LoadComparativeRetrieval(query),
            lambda value: self._comparison_loaded(seq, generation, query, value),
            lambda error: self._comparison_failed(seq, generation, query, error),
        )

    def _comparison_loaded(self, seq: int, generation: int, query: ComparativeQuery, value: object) -> bool:
        if (
            seq != self._comparison_seq
            or generation != self._generation
            or not self._project_open
            or self._closing
            or self._comparison_query != query
        ):
            return False
        if not isinstance(value, ComparativeRetrieval) or value.query != query:
            self._comparison_result = None
            self._comparison_shown = None
            self.comparison_panel.show_error(messages.COMPARISON_MISMATCH)
            self._show("error", messages.COMPARISON_MISMATCH)
            self._update_actions()
            return True
        self._comparison_result = value
        self._comparison_shown = shown_comparison(value)
        self.comparison_panel.show_results(value)
        self._update_actions()
        return True

    def _comparison_failed(self, seq: int, generation: int, query: ComparativeQuery, error: ErrorInfo) -> bool:
        if (
            seq != self._comparison_seq
            or generation != self._generation
            or not self._project_open
            or self._closing
            or self._comparison_query != query
        ):
            return False
        msg = messages.comparison_error_text(error, error.reason, entity=error.entity, field=error.field)
        self._dismiss_comparison_context_dialog()
        self._comparison_result = None
        self._comparison_shown = None
        if error.code == "REFERENCE_NOT_FOUND":
            self._comparison_query = None
            self._comparison_options = None
            self.comparison_panel.clear_comparison(notice=msg)
        else:
            self.comparison_panel.show_error(msg)
        self._show("error" if error.category == "internal" or error.integrity else "refusal", msg)
        self._update_actions()
        return True

    def _navigate_from_comparison(self, view: object) -> None:
        """ID-based jump from a comparative slice quotation to its passage in Documento tab 0."""
        if self._closing or not self._project_open or not isinstance(view, QuotationView):
            return
        self._navigate(view.document_id, view.quotation_id)

    def _open_comparison_quotation_context(self, view: object, launcher: object) -> None:
        """Dispatch LoadQuotationContext directly and open modal ContextDialog (decoupled from A9.3 ContextPreview)."""
        if self._closing or not self._project_open or not isinstance(view, QuotationView):
            return
        try:
            anchor = CpRange(view.revision_id, view.revision_text_sha256, view.start, view.end)
        except InvalidRangeError:
            self._show("refusal", messages.CONTEXT_STALE_REFERENCE)
            return
        self._comparison_context_seq += 1
        seq = self._comparison_context_seq
        generation = self._generation
        request = LoadQuotationContext(view.quotation_id, anchor)
        focus_widget = launcher if isinstance(launcher, QWidget) else None
        self._submit(
            request,
            lambda value: self._comparison_context_loaded(
                seq, generation, request, view.document_id, focus_widget, value
            ),
            lambda error: self._comparison_context_failed(seq, generation, error),
        )

    def _comparison_context_loaded(
        self,
        seq: int,
        generation: int,
        request: LoadQuotationContext,
        document_id: DocumentId,
        launcher: QWidget | None,
        value: object,
    ) -> bool:
        if (
            seq != self._comparison_context_seq
            or generation != self._generation
            or not self._project_open
            or self._closing
        ):
            return False
        if (
            not isinstance(value, QuotationContext)
            or value.quotation_id != request.quotation_id
            or value.anchor != request.anchor
            or value.document_id != document_id
        ):
            self._show("error", messages.CONTEXT_MISMATCH)
            return True
        self._dismiss_comparison_context_dialog()
        name = self._document_names.get(value.document_id, "")
        if not name and self._comparison_result is not None:
            name = next(
                (d.name for d in self._comparison_result.document_names if d.document_id == value.document_id), ""
            )
        dialog = ContextDialog(self, value, name, can_navigate=self._can_go_to_context(value))
        self._comparison_context_dialog = dialog
        try:
            dialog.exec()
        finally:
            self._comparison_context_dialog = None
        navigate = dialog.wants_navigation and not dialog.dismissed
        dialog.deleteLater()
        if (
            navigate
            and self._project_open
            and not self._closing
            and generation == self._generation
            and self._can_go_to_context(value)
        ):
            self._navigate(value.document_id, value.quotation_id)
            return True
        self._restore_focus_widget(launcher)
        return True

    def _comparison_context_failed(self, seq: int, generation: int, error: ErrorInfo) -> bool:
        if seq != self._comparison_context_seq or generation != self._generation or self._closing:
            return False
        kind = "error" if error.category == "internal" or error.integrity else "refusal"
        self._show(kind, messages.context_error_text(error, error.reason))
        return True

    # --- shutdown ----------------------------------------------------------------------------------------------------

    def closeEvent(self, event: QCloseEvent) -> None:  # Qt override
        if not self._closing and self._project_open and self.memos_panel.is_dirty():
            invoker = QApplication.focusWidget() or self.focusWidget()
            choice = self.prompts.confirm_unsaved_memo(self)
            if choice == "cancel":
                event.ignore()
                self._restore_focus_widget(invoker)
                return
            if choice == "save":
                event.ignore()

                def finish_close() -> None:
                    self.close()

                self._save_memo_and_then(finish_close)
                return
        self._dismiss_context_dialog()
        self._dismiss_memo_evidence_dialog()
        self._dismiss_comparison_context_dialog()
        self._dismiss_refi_report_dialog()
        self._dismiss_licenses_dialog()
        if not self._closing:
            self._closing = True  # from now on nothing new is submitted
            if self._accessibility_hints is not None:
                with contextlib.suppress(RuntimeError, TypeError):
                    self._accessibility_hints.contrastPreferenceChanged.disconnect(self._on_contrast_preference_changed)
                self._accessibility_hints = None
                self._style_hints = None
            self._show("info", messages.CLOSING)
            self._refresh()
            self.worker.begin_shutdown()
            # The operation in progress completes on the worker thread (never interrupted); meanwhile the window keeps
            # repainting, ignoring user input, instead of freezing without explanation.
            while not self.worker.wait(50):
                QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
            QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)  # deliver final replies
            for request_id, pending in list(self._pending.items()):
                self.request_log.append((request_id, type(pending.request).__name__, "discarded"))
            self._pending.clear()
        event.accept()
