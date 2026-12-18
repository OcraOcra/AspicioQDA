"""Quotation and coding action handlers extracted from ``MainWindow`` (Issue #2).

The controller owns the presentation-side workflow for creating quotations, coding selected passages (``Ctrl+K``),
coding the quotation selected in the document panel, applying codes (``apply_code``) and removing a coding. It only
talks to the window, the worker request objects and the application query DTOs; it never touches storage or SQL, so
the ``ui -> app -> domain`` layer boundary stays intact.

**No duplicate quotation on Ctrl+K after Ctrl+Q.** Before submitting ``CreateQuotation``, the controller looks for an
existing quotation of the active document (same revision id and text hash, exact same code-point ``(start, end)``
anchor, never snapped to grapheme boundaries) or, when the text selection is empty, the quotation currently selected in
the right-hand document panel. If one exists, its ``quotation_id`` is reused and the picked code is applied to it
(``ApplyCode``); no second quotation is created. A brand-new selection still creates a new quotation exactly as before.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PySide6.QtWidgets import QApplication, QWidget

from aspicioqda.app.commands import CodingRemoval, QuotationReport
from aspicioqda.app.queries import CodingView, QuotationView
from aspicioqda.domain.ids import CodeId, CodingId, DocumentId, QuotationId
from aspicioqda.domain.offsets import CpRange, InvalidRangeError
from aspicioqda.ui import messages
from aspicioqda.ui.code_picker import CodePick, ExistingCodePick, NewCodePick, code_picker_name_is_blank
from aspicioqda.ui.quotation_highlights import random_pastel_color
from aspicioqda.ui.text_bridge import SelectionRefused
from aspicioqda.ui.worker import ApplyCode, CreateCode, CreateQuotation, ErrorInfo, RemoveCoding

if TYPE_CHECKING:
    from aspicioqda.ui.main_window import MainWindow


def display_snippet(text: str, limit: int = 60) -> str:
    """Single-line display preview only (strips outer whitespace; stored text and ranges are never changed)."""
    snippet = text.replace("\n", " ").strip()
    return snippet if len(snippet) <= limit else snippet[: limit - 3] + "..."


def quotation_reference(view: QuotationView) -> str:
    """The stable ``{doc}:{cita}`` display reference of a quotation view."""
    return messages.quotation_reference_text(view.document_number, view.quotation_number)


def quotation_preview(view: QuotationView, *, reference: str | None = None) -> str:
    """Short content-bearing label of a quotation (used by the list, memos and removal confirmation)."""
    snippet = display_snippet(view.text_snapshot)
    prefix = reference if reference is not None else (str(view.quotation_number) if view.quotation_number else "")
    return f"{prefix} {snippet}".strip()


def quotation_tooltip(view: QuotationView, *, extra: str | None = None) -> str:
    """Hover tooltip with human reference and exact code-point position for technical traceability."""
    tip = messages.quotation_position_tooltip(quotation_reference(view), view.start, view.end)
    return f"{tip}\n{extra}" if extra else tip


@dataclass(frozen=True, slots=True)
class _CodingTarget:
    """Where a coding action must land: a new anchor of the active document, or an existing quotation to reuse."""

    document_id: DocumentId
    anchor: CpRange | None
    quotation_id: QuotationId | None


@dataclass(frozen=True, slots=True)
class _CodingRemovalRequest:
    """One explicit coding unlink plus the session state captured before any modal prompt."""

    view: QuotationView
    coding: CodingView
    generation: int
    invoker: QWidget | None


def _coding_present(view: QuotationView, coding_id: CodingId) -> bool:
    return any(coding.coding_id == coding_id for coding in view.codings)


class CodingController:
    """Presentation handlers for quotations and codings; owned by one ``MainWindow``."""

    def __init__(self, window: MainWindow) -> None:
        self.window = window
        self._last_code_color: str | None = None
        self._code_color_generation = -1

    def next_code_color(self) -> str:
        """Curated pastel colour for a new code, never repeating the previous new-code colour of this session."""
        window = self.window
        previous = self._last_code_color if self._code_color_generation == window._generation else None
        color = random_pastel_color(None if previous is None else previous.upper()).lower()  # stored form: #rrggbb
        self._last_code_color = color
        self._code_color_generation = window._generation
        return color

    def create_code(self, parent_id: CodeId | None) -> None:
        """Create a new code at the root, or under ``parent_id`` ("Nuevo subc\u00f3digo")."""
        window = self.window
        if not window._may_start_change() or not window._project_open:
            return
        name = window._run_modal_prompt(lambda: window.prompts.code_name(window))
        if name is None:
            return
        window._submit(
            CreateCode(name, parent_id, self.next_code_color()),
            lambda code_id: window._reload_codes(select=CodeId(str(code_id))),
        )

    # --- quotation creation and code application ------------------------------------------------------------------

    def _selected_anchor(self) -> tuple[DocumentId, CpRange] | None:
        window = self.window
        binding = window._binding
        if binding is None:
            window._show("refusal", messages.SELECTION["no_document"])
            return None
        try:
            return binding.document_id, binding.selection(window.text_view)
        except SelectionRefused as exc:
            window._show("refusal", messages.SELECTION.get(exc.reason, messages.SELECTION["invalid_range"]))
            return None

    def _selected_document_quotation(self) -> QuotationView | None:
        """The quotation selected in the right-hand document panel, if it belongs to the active document."""
        window = self.window
        quotation_id = window._selected_id(window.document_quotations)
        if quotation_id is None:
            return None
        binding = window._binding
        if binding is None:
            return None
        view = window._quotations.get(quotation_id)
        if view is None:
            return None
        if view.document_id != binding.document_id:
            return None
        return view

    def _quotation_for_anchor(self, document_id: DocumentId, anchor: CpRange) -> QuotationView | None:
        """An existing quotation of ``document_id`` with the exact same typed ``(start, end)`` anchor, if any.

        Several quotations may legitimately share one range; the one currently selected in the right-hand document
        panel is preferred over an arbitrary first match.
        """
        window = self.window
        selected_id = window._selected_id(window.document_quotations)
        fallback: QuotationView | None = None
        for view in window._quotations.values():
            if view.document_id != document_id:
                continue
            try:
                stored = CpRange(view.revision_id, view.revision_text_sha256, view.start, view.end)
            except InvalidRangeError:  # pragma: no cover - stored quotations are validated on write and read
                continue
            if stored != anchor:
                continue
            if view.quotation_id == selected_id:
                return view
            if fallback is None:
                fallback = view
        return fallback

    def _resolve_coding_target(self) -> _CodingTarget | None:
        """Resolve the selection to a new or existing quotation, or the selected panel quotation when it is empty."""
        window = self.window
        binding = window._binding
        if binding is None:
            window._show("refusal", messages.SELECTION["no_document"])
            return None
        try:
            anchor = binding.selection(window.text_view)
        except SelectionRefused as exc:
            if exc.reason != "empty_selection":
                window._show("refusal", messages.SELECTION.get(exc.reason, messages.SELECTION["invalid_range"]))
                return None
            selected = self._selected_document_quotation()
            if selected is None:
                window._show("refusal", messages.SELECTION["empty_selection"])
                return None
            return _CodingTarget(binding.document_id, None, selected.quotation_id)
        existing = self._quotation_for_anchor(binding.document_id, anchor)
        return _CodingTarget(binding.document_id, anchor, None if existing is None else existing.quotation_id)

    def create_quotation(self) -> None:
        window = self.window
        if not window._may_start_change():
            return
        selected = self._selected_anchor()
        if selected is not None:
            document_id, anchor = selected
            window._submit(CreateQuotation(document_id, anchor), self._quotation_created)

    def create_quotation_and_code(self) -> None:
        """Two separate changes: create the quotation, then (only if it was saved) apply the selected code to it.

        When the selection already has an exact quotation (or a quotation is selected in the document panel and the
        selection is empty), that quotation is reused and only the code is applied.
        """
        window = self.window
        if not window._may_start_change():
            return
        code = window.codes.current_node()
        if code is None:
            window._show("refusal", messages.SELECTION["no_code"])
            return
        if not code.is_codable:
            window._show("refusal", messages.NOT_CODABLE)
            return
        target = self._resolve_coding_target()
        if target is None:
            return
        code_id = code.code_id
        if target.quotation_id is not None:
            quotation_id = target.quotation_id
            document_id = target.document_id
            window._submit(
                ApplyCode(quotation_id, code_id),
                lambda _value: self._code_applied(document_id, quotation_id, code_id),
            )
            return
        assert target.anchor is not None
        window._submit(
            CreateQuotation(target.document_id, target.anchor),
            lambda value: self._quotation_created(value, code_id),
        )

    @staticmethod
    def _saved_text(report: QuotationReport) -> str:
        if report.splits_cluster:
            return messages.split_warning_text(report.split_start is not None, report.split_end is not None)
        return messages.QUOTATION_SAVED

    def _quotation_created(self, value: object, code_id: CodeId | None = None) -> None:
        window = self.window
        assert isinstance(value, QuotationReport)
        window._show("warning" if value.splits_cluster else "info", self._saved_text(value))
        window._reload_quotations(value.document_id, select=value.quotation_id)
        if code_id is not None:  # the quotation is saved; coding it is a separate change that may fail on its own
            window._submit(
                ApplyCode(value.quotation_id, code_id),
                lambda _value: self._chained_code_applied(value, code_id),
                lambda error: self._chained_code_failed(error),
            )

    def _chained_code_applied(self, report: QuotationReport, code_id: CodeId) -> None:
        window = self.window
        self._touch_recent_code(code_id)
        if report.splits_cluster:
            window._show("warning", f"{self._saved_text(report)} {messages.CODE_APPLIED}")
        else:
            window._show("info", messages.QUOTATION_SAVED_AND_CODED)
        self._refresh_codings(report.document_id, report.quotation_id)

    def _touch_recent_code(self, code_id: CodeId) -> None:
        """Record a code as most recently applied for the session-only Ctrl+K picker order."""
        with contextlib.suppress(ValueError):
            self.window._recent_code_ids.remove(code_id)
        self.window._recent_code_ids.insert(0, code_id)
        del self.window._recent_code_ids[12:]

    def _refresh_codings(
        self, document_id: DocumentId, quotation_id: QuotationId | None, *, clear_active: bool = False
    ) -> None:
        """After a coding change: the codes shown on the document's quotations and the coded-quotation results."""
        window = self.window
        self._reload_shown_document_quotations(document_id, quotation_id, clear_active)
        code = window.codes.current_code_id()
        if code is not None:
            window._reload_coded(CodeId(code))
        window._comparison_codings_changed()

    def _reload_shown_document_quotations(
        self, document_id: DocumentId, quotation_id: QuotationId | None, clear_active: bool
    ) -> None:
        window = self.window
        binding = window._binding
        if binding is None:
            return
        if binding.document_id != document_id:
            return
        window._reload_quotations(document_id, select=quotation_id, clear_active=clear_active)

    def _chained_code_failed(self, error: ErrorInfo) -> None:
        window = self.window
        window._show("partial", messages.coding_failed_text(window._error_text(error)))

    # --- applying a code and removing a coding --------------------------------------------------------------------

    def remove_coding(self) -> None:
        """Unlink one code from the selected quotation after an explicit confirmation (nothing else is deleted)."""
        window = self.window
        if not window._may_start_change():
            return
        if not window._project_open:
            return
        view = self._selected_removal_view()
        if view is None:
            return
        invoker = QApplication.focusWidget() or window.focusWidget()
        generation = window._generation
        choice = self._select_coding_to_remove(view, invoker)
        if choice is None:
            return
        self._unlink_coding(_CodingRemovalRequest(view, choice, generation, invoker))

    def remove_coding_from(self, quotation_id: QuotationId, code_id: CodeId) -> None:
        """Unlink one explicit coding chosen from the viewer context menu (the code is already picked)."""
        window = self.window
        if not window._may_start_change():
            return
        if not window._project_open:
            return
        request = self._removal_request_for(quotation_id, code_id)
        if request is None:
            return
        self._unlink_coding(request)

    def _removal_request_for(self, quotation_id: QuotationId, code_id: CodeId) -> _CodingRemovalRequest | None:
        window = self.window
        view = window._quotations.get(quotation_id)
        if view is None:
            window._show("refusal", messages.SELECTION["no_quotation"])
            return None
        coding = next((item for item in view.codings if item.code_id == code_id), None)
        if coding is None:
            window._show("refusal", messages.REMOVAL_STALE)
            return None
        invoker = QApplication.focusWidget() or window.text_view
        return _CodingRemovalRequest(view, coding, window._generation, invoker)

    def _unlink_coding(self, request: _CodingRemovalRequest) -> None:
        window = self.window
        if not self._removal_session_current(request):
            return
        text = messages.remove_confirmation_text(request.coding.code_name, quotation_preview(request.view))
        confirmed = window._run_modal_prompt(
            lambda: window.prompts.confirm_removal(window, text), invoker=request.invoker
        )
        if not confirmed:
            self._show_removal_cancelled()
            return
        if not self._removal_session_current(request):
            return
        self._submit_removal(request)

    def _show_removal_cancelled(self) -> None:
        window = self.window
        if window._closing:
            return
        if not window._project_open:
            return
        window._show("info", messages.REMOVAL_CANCELLED)

    def _removal_session_current(self, request: _CodingRemovalRequest) -> bool:
        window = self.window
        if window._closing:
            return False
        if not window._project_open:
            return False
        if request.generation != window._generation:
            return False
        if not window._may_start_change():
            return False
        view = window._quotations.get(request.view.quotation_id)
        if view is None:
            return False
        return _coding_present(view, request.coding.coding_id)

    def _submit_removal(self, request: _CodingRemovalRequest) -> None:
        window = self.window
        view = request.view
        window._submit(
            RemoveCoding(request.coding.coding_id, view.quotation_id, request.coding.code_id),
            lambda value: self._coding_removed(value, view.document_id),
            lambda error: self._removal_failed(error, view.document_id, view.quotation_id),
        )

    def _selected_removal_view(self) -> QuotationView | None:
        window = self.window
        view = window._quotations.get(window._selected_id(window.document_quotations) or "")
        if view is None:
            window._show("refusal", messages.SELECTION["no_quotation"])
            return None
        if not view.codings:
            window._show("info", messages.QUOTATION_HAS_NO_CODES)
            return None
        return view

    def _select_coding_to_remove(self, view: QuotationView, invoker: QWidget | None) -> CodingView | None:
        """Pick the coding to unlink: the only one, or the one chosen in the prompt; ``None`` when cancelled."""
        window = self.window
        if len(view.codings) <= 1:
            return view.codings[0]
        selected_code = window.codes.current_code_id()
        current = next((i for i, c in enumerate(view.codings) if c.code_id == selected_code), 0)
        labels = tuple(f"{i}. {c.code_name}" for i, c in enumerate(view.codings, start=1))
        index = window._run_modal_prompt(lambda: window.prompts.choose_coding(window, labels, current), invoker=invoker)
        if index is None or not 0 <= index < len(view.codings):
            window._show("info", messages.REMOVAL_CANCELLED)
            return None
        return view.codings[index]

    def _coding_removed(self, value: object, document_id: DocumentId) -> None:
        window = self.window
        assert isinstance(value, CodingRemoval)
        window.quotation._clear_active_overlay()
        window._show("info", messages.CODING_REMOVED if value.remaining_codings else messages.CODING_REMOVED_LAST)
        self._refresh_codings(document_id, value.quotation_id, clear_active=True)

    def _removal_failed(self, error: ErrorInfo, document_id: DocumentId, quotation_id: QuotationId) -> None:
        window = self.window
        window._show(
            "error" if error.category == "internal" else "refusal", messages.removal_failed_text(error, error.reason)
        )
        self._refresh_codings(document_id, quotation_id)  # show what is actually stored now; never retried

    def apply_code(self) -> None:
        """Apply the selected code to the selected, existing quotation (also the retry after a partial success)."""
        window = self.window
        if not window._may_start_change() or not window._project_open:
            return
        quotation = window._selected_id(window.document_quotations)
        code = window.codes.current_node()
        if quotation is None:
            window._show("refusal", messages.SELECTION["no_quotation"])
            return
        if code is None:
            window._show("refusal", messages.SELECTION["no_code"])
            return
        if not code.is_codable:
            window._show("refusal", messages.NOT_CODABLE)  # a category: only its subcodes are applied
            return
        view = window._quotations.get(quotation)
        if view is None:
            window._show("refusal", messages.SELECTION["no_quotation"])
            return
        quotation_id, document_id = view.quotation_id, view.document_id
        code_id = code.code_id
        window._submit(
            ApplyCode(quotation_id, code_id),
            lambda _value: self._code_applied(document_id, quotation_id, code_id),
        )

    def _code_applied(self, document_id: DocumentId, quotation_id: QuotationId, code_id: CodeId | None = None) -> None:
        window = self.window
        if code_id is not None:
            self._touch_recent_code(code_id)
        window._show("info", messages.CODE_APPLIED)
        self._refresh_codings(document_id, quotation_id)

    # --- Ctrl+K code picker and Ctrl+Q quotation shortcut (Tier A A5/A6) ------------------------------------------

    def code_selected_passage(self) -> None:
        """Ctrl+K: pick an existing code or create a new one and code the selection without duplicating a quotation."""
        window = self.window
        if not window._may_start_change() or not window._project_open:
            return
        target = self._resolve_coding_target()
        if target is None:
            return
        generation = window._generation
        invoker = QApplication.focusWidget() or window.text_view
        nodes = window._code_nodes_snapshot()
        recent = tuple(window._recent_code_ids)
        pick = window._run_modal_prompt(lambda: window.prompts.choose_code(window, nodes, recent), invoker=invoker)
        if not self._validate_pick_session(pick, generation, target):
            return
        assert pick is not None
        if isinstance(pick, ExistingCodePick):
            self._apply_existing_code_pick(target, pick)
            return
        self._apply_new_code_pick(target, pick)

    def _validate_pick_session(self, pick: CodePick | None, generation: int, target: _CodingTarget) -> bool:
        window = self.window
        if pick is None:
            return False
        if window._closing:
            return False
        if not window._project_open:
            return False
        if generation != window._generation:
            return False
        if not window._may_start_change():
            return False
        target_again = self._resolve_coding_target()
        if target_again is None:
            return False
        if target_again != target:
            window._show("refusal", messages.SELECTION["stale_binding"])
            return False
        return True

    def _apply_existing_code_pick(self, target: _CodingTarget, pick: ExistingCodePick) -> None:
        window = self.window
        node = window.codes.node(pick.code_id)
        if node is None or not node.is_codable:
            window._show("refusal", messages.NOT_CODABLE)
            return
        code_id = pick.code_id
        if target.quotation_id is not None:
            quotation_id = target.quotation_id
            document_id = target.document_id
            window._submit(
                ApplyCode(quotation_id, code_id),
                lambda _value: self._code_applied(document_id, quotation_id, code_id),
            )
            return
        assert target.anchor is not None
        window._submit(
            CreateQuotation(target.document_id, target.anchor),
            lambda value: self._quotation_created(value, code_id),
        )

    def _apply_new_code_pick(self, target: _CodingTarget, pick: NewCodePick) -> None:
        window = self.window
        if code_picker_name_is_blank(pick.name):
            window._show("refusal", messages.CODE_PICKER_WHITESPACE_NAME)
            return
        if target.quotation_id is not None:
            quotation_id = target.quotation_id
            document_id = target.document_id
            window._submit(
                CreateCode(pick.name, color=self.next_code_color()),
                lambda code_id: self._apply_picked_new_code_to_quotation(code_id, document_id, quotation_id),
            )
            return
        assert target.anchor is not None
        window._submit(
            CreateQuotation(target.document_id, target.anchor),
            lambda value: self._quotation_created_for_new_code(value, pick.name),
        )

    def _quotation_created_for_new_code(self, value: object, name: str) -> None:
        window = self.window
        assert isinstance(value, QuotationReport)
        window._show("warning" if value.splits_cluster else "info", self._saved_text(value))
        window._reload_quotations(value.document_id, select=value.quotation_id)
        window._submit(
            CreateCode(name, color=self.next_code_color()),
            lambda code_id: self._apply_picked_new_code(value, CodeId(str(code_id))),
            self._picked_new_code_failed,
        )

    def _apply_picked_new_code(self, report: QuotationReport, code_id: CodeId) -> None:
        window = self.window
        self._touch_recent_code(code_id)
        window._submit(
            ApplyCode(report.quotation_id, code_id),
            lambda _value: self._chained_code_applied(report, code_id),
            self._chained_code_failed,
        )
        window._reload_codes(select=code_id)

    def _apply_picked_new_code_to_quotation(
        self, value: object, document_id: DocumentId, quotation_id: QuotationId
    ) -> None:
        """The picked new code already exists (CreateCode succeeded); apply it to the reused quotation.

        The quotation is reused and never created again. If applying the new code fails, the code stays in the
        codebook and the quotation stays unchanged; the partial-success message says exactly that.
        """
        window = self.window
        code_id = CodeId(str(value))
        window._submit(
            ApplyCode(quotation_id, code_id),
            lambda _applied: self._code_applied(document_id, quotation_id, code_id),
            self._picked_new_code_apply_failed,
        )
        window._reload_codes(select=code_id)

    def _picked_new_code_apply_failed(self, error: ErrorInfo) -> None:
        window = self.window
        window._show("partial", messages.new_code_apply_failed_text(window._error_text(error)))

    def _picked_new_code_failed(self, error: ErrorInfo) -> None:
        window = self.window
        window._show("partial", messages.coding_failed_text(window._error_text(error)))
        if window._project_open and not window._closing:
            window._refresh_codebook()
