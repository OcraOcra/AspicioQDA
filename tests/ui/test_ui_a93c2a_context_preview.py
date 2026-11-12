"""Stage A9.3c2a: the isolated quotation context preview widget (``ui.context_preview``).

The widget is driven directly with synthetic immutable ``QuotationContext`` DTOs. There is no ``ProjectSession``, no
worker, no main window and no project on disk. The oracle for the displayed text is never ``toPlainText`` (it turns
NBSP into a space and U+2028/U+2029 into LF): it is ``QTextDocument.toRawText()`` compared with the expected text where
each LF became the block separator U+2029, exactly as ``text_bridge`` checks a displayed revision. The formatting oracle
reads the document's fragments and compares them with the formats the three pieces must have.
"""

import dataclasses
import html

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPlainTextEdit, QWidget

from aspicioqda.app.context import QuotationContext
from aspicioqda.domain.ids import DocumentId, QuotationId, RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.text.context import (
    ContextSide,
    ContextWindow,
    SideStatus,
    SplitStatus,
    context_window,
)
from aspicioqda.text.hashing import sha256_text
from aspicioqda.ui import context_preview as cp
from aspicioqda.ui.context_preview import ContextPreview, ContextPreviewState
from aspicioqda.ui.text_bridge import expected_raw_text

ASTRAL = "\U0001f600"
COMBINING = "e\u0301"  # e + COMBINING ACUTE ACCENT
ZWJ_FAMILY = "\U0001f468\u200d\U0001f469\u200d\U0001f467"
NBSP = "a\u00a0b"
SEPARATOR = "\u2029"
AVAILABLE, UNAVAILABLE = SideStatus.AVAILABLE, SideStatus.UNAVAILABLE


def make_context(
    before: str = "antes ",
    quotation: str = "la cita",
    after: str = " despu\u00e9s",
    *,
    current: bool = True,
    seq: int = 2,
    before_status: SideStatus = AVAILABLE,
    after_status: SideStatus = AVAILABLE,
    start_split: SplitStatus = SplitStatus.NOT_SPLIT,
    end_split: SplitStatus = SplitStatus.NOT_SPLIT,
    start: int = 100,
) -> QuotationContext:
    """A synthetic DTO. An UNAVAILABLE side has no edge and no text, as the engine produces it."""
    anchor = CpRange(RevisionId(new_id()), sha256_text("x"), CodePoint(start), CodePoint(start + len(quotation)))
    side_before = (
        ContextSide(AVAILABLE, CodePoint(start - len(before)), before)
        if before_status is AVAILABLE
        else ContextSide(UNAVAILABLE, None, "")
    )
    side_after = (
        ContextSide(AVAILABLE, CodePoint(anchor.end + len(after)), after)
        if after_status is AVAILABLE
        else ContextSide(UNAVAILABLE, None, "")
    )
    window = ContextWindow(anchor, 160, 64, side_before, side_after, start_split, end_split, 0)
    return QuotationContext(
        QuotationId(new_id()), DocumentId(new_id()), anchor.revision_id, seq, current, anchor, quotation, window
    )


def shown(context: QuotationContext) -> str:
    """The text the preview must hold: the available sides and the quotation, nothing else."""
    before = context.before.text if context.before.status is AVAILABLE else ""
    after = context.after.text if context.after.status is AVAILABLE else ""
    return before + context.text + after


@pytest.fixture
def preview(qapp: QApplication) -> ContextPreview:
    widget = ContextPreview()
    yield_widget = widget
    return yield_widget


def runs(preview: ContextPreview) -> list[list[tuple[str, bool, bool]]]:
    """Per block, the merged runs ``(text, bold, underline)`` as the document holds them."""
    blocks: list[list[tuple[str, bool, bool]]] = []
    block = preview.body.document().begin()
    while block.isValid():
        merged: list[tuple[str, bool, bool]] = []
        iterator = block.begin()
        while not iterator.atEnd():
            fragment = iterator.fragment()
            fmt = fragment.charFormat()
            item = (fragment.text(), fmt.fontWeight() == QFont.Weight.Bold, fmt.fontUnderline())
            if merged and merged[-1][1:] == item[1:]:
                merged[-1] = (merged[-1][0] + item[0], item[1], item[2])
            else:
                merged.append(item)
            iterator += 1
        blocks.append(merged)
        block = block.next()
    return blocks


def expected_runs(before: str, quotation: str, after: str) -> list[list[tuple[str, bool, bool]]]:
    """What ``runs`` must return: each LF starts a new block; the quotation is bold and underlined, nothing else is."""
    chars = [(c, False) for c in before] + [(c, True) for c in quotation] + [(c, False) for c in after]
    blocks: list[list[tuple[str, bool, bool]]] = [[]]
    for char, bold in chars:
        if char in ("\n", SEPARATOR):  # Qt starts a block for LF and for U+2029 alike
            blocks.append([])
            continue
        current = blocks[-1]
        if current and current[-1][1] == bold:
            current[-1] = (current[-1][0] + char, bold, bold)
        else:
            current.append((char, bold, bold))
    return blocks


# --- the four states ------------------------------------------------------------------------------


def test_the_initial_state_is_empty_with_a_spanish_instruction(preview: ContextPreview) -> None:
    assert preview.state is ContextPreviewState.EMPTY
    assert preview.message_text() == cp.EMPTY_TEXT == "Seleccione una cita codificada para ver su contexto."
    assert preview.source_text() == ""
    assert not preview.navigation_enabled
    assert preview.back_button.isEnabled()
    assert (preview.range_line.text(), preview.notes_line.text()) == ("", "")


def test_loading_shows_no_stale_quotation(preview: ContextPreview) -> None:
    preview.show_context(
        make_context("secreto previo ", "texto viejo", " y su final"), "Entrevista 1", can_navigate=True
    )
    preview.show_loading()
    assert preview.state is ContextPreviewState.LOADING
    assert preview.message_text() == cp.LOADING_TEXT
    assert preview.source_text() == ""
    whole = preview.body.document().toRawText() + preview.title_line.text() + preview.range_line.text()
    assert not any(word in whole for word in ("secreto", "viejo", "final", "Entrevista"))
    assert preview.range_line.text() == preview.notes_line.text() == ""
    assert not preview.navigation_enabled
    assert preview.back_button.isEnabled()
    assert runs(preview) == [[(cp.LOADING_TEXT, False, False)]]


def test_a_failure_clears_everything_and_shows_the_callers_sentence(preview: ContextPreview) -> None:
    preview.show_context(
        make_context("secreto previo ", "texto viejo", " y su final"), "Entrevista 1", can_navigate=True
    )
    sentence = "La cita cambi\u00f3. Seleccione la cita de nuevo. (REVISION_MISMATCH)"
    preview.show_failure(sentence)
    assert preview.state is ContextPreviewState.FAILURE
    assert preview.message_text() == sentence
    assert preview.body.document().toRawText() == sentence  # nothing of the earlier text is left
    assert preview.source_text() == ""
    assert runs(preview) == [[(sentence, False, False)]]
    assert (preview.title_line.text(), preview.range_line.text(), preview.notes_line.text()) == (cp.TITLE, "", "")
    assert preview.body.accessibleName() == cp.BODY_ACCESSIBLE_FAILURE
    assert preview.body.accessibleDescription() == sentence
    assert not preview.navigation_enabled
    assert preview.back_button.isEnabled()
    assert not preview.body.document().isUndoRedoEnabled()


def test_a_context_after_a_failure_shows_only_the_new_quotation(preview: ContextPreview) -> None:
    preview.show_failure("No se pudo.")
    context = make_context("a ", "nueva", " b")
    preview.show_context(context, "Doc", can_navigate=True)
    assert preview.state is ContextPreviewState.CONTEXT
    assert preview.source_text() == "a nueva b"
    assert preview.message_text() == ""
    assert "No se pudo" not in preview.body.document().toRawText()


def test_returning_to_empty_clears_a_context(preview: ContextPreview) -> None:
    preview.show_context(make_context(), "Doc", can_navigate=True)
    preview.show_empty()
    assert preview.state is ContextPreviewState.EMPTY
    assert preview.body.document().toRawText() == cp.EMPTY_TEXT
    assert preview.body.accessibleName() == cp.BODY_ACCESSIBLE_EMPTY
    assert not preview.navigation_enabled


# --- exact text -----------------------------------------------------------------------------------

UNICODE_CASES = {
    "ascii": ("antes ", "la cita", " despu\u00e9s"),
    "astral": (f"x{ASTRAL}y ", f"{ASTRAL}{ASTRAL}", f" {ASTRAL}"),
    "combining": (f"{COMBINING}{COMBINING} ", f"n{COMBINING}\u0303", f" {COMBINING}"),
    "zwj": (f"{ZWJ_FAMILY} ", f"{ZWJ_FAMILY}{ZWJ_FAMILY}", f" {ZWJ_FAMILY}"),
    "nbsp": (f"{NBSP} ", f"{NBSP}\u00a0", f"\u00a0{NBSP}"),
    "lf": ("uno\ndos\n", "tres\ncuatro", "\ncinco\n\nseis"),
    "lf_at_the_quotation_edges": ("uno\n", "\ndos\n", "\ntres"),
    "line_separator": ("a\u2028b ", "c\u2028d", " e\u2028"),
    "paragraph_separator_is_a_block_break": ("a\u2029b ", "c", " d"),
    "mixed": (f"\u00a0{ASTRAL}\n{COMBINING}", f"{ZWJ_FAMILY}\n\u00a0\u2028", f"\u00a0\n{ASTRAL}{COMBINING}"),
    "tabs_and_controls": ("\tuno\u0001 ", "\tdos\u007f", " \u200b\u200e"),
    "noncharacter_and_private_use": ("\ue000 ", "\U0010ffff", " \ufffe"),
}


@pytest.mark.parametrize("case", UNICODE_CASES)
def test_the_displayed_text_is_exactly_the_three_pieces(preview: ContextPreview, case: str) -> None:
    before, quotation, after = UNICODE_CASES[case]
    preview.show_context(make_context(before, quotation, after), "Doc", can_navigate=True)
    assert preview.state is ContextPreviewState.CONTEXT
    raw = preview.source_text()
    assert raw == expected_raw_text(before + quotation + after)
    assert raw.replace(SEPARATOR, "\n") == (before + quotation + after).replace(SEPARATOR, "\n")
    # one UTF-16 unit of the document for every unit of the text (plus the final block end Qt counts)
    assert preview.body.document().characterCount() - 1 == len((before + quotation + after).encode("utf-16-le")) // 2


def test_nbsp_is_kept_where_toplaintext_would_turn_it_into_a_space(preview: ContextPreview) -> None:
    preview.show_context(make_context("a\u00a0", "b\u00a0c", "\u00a0d"), "Doc", can_navigate=True)
    assert "\u00a0" in preview.source_text()
    assert preview.source_text().count("\u00a0") == 3
    assert "\u00a0" not in preview.body.toPlainText()  # which is why toPlainText is never the oracle


def test_nothing_is_added_to_the_text(preview: ContextPreview) -> None:
    preview.show_context(make_context("a", "b", "c"), "Doc", can_navigate=True)
    assert preview.source_text() == "abc"
    for forbidden in ("\u2026", "...", "\u00ab", "\u00bb", '"', "\ufffd", "<", ">"):
        assert forbidden not in preview.source_text()


def test_html_in_the_source_text_is_shown_literally(preview: ContextPreview) -> None:
    before, quotation, after = "<b>uno</b> ", "<img src=x> &amp;", " <script>"
    preview.show_context(make_context(before, quotation, after), "Doc", can_navigate=True)
    assert preview.source_text() == before + quotation + after
    assert runs(preview) == expected_runs(before, quotation, after)


def test_a_text_qt_cannot_hold_exactly_is_never_shown_approximately(preview: ContextPreview) -> None:
    preview.show_context(make_context("antes ", "viejo", " fin"), "Doc", can_navigate=True)
    for bad in ("a\rb", "a\ufdd0b", "a\ufdd1b"):
        preview.show_context(make_context("x ", bad, " y"), "Doc", can_navigate=True)
        assert preview.state is ContextPreviewState.FAILURE
        assert preview.message_text() == cp.NOT_EXACT_TEXT
        assert preview.source_text() == ""
        assert "viejo" not in preview.body.document().toRawText()
        assert bad not in preview.body.document().toRawText()
        assert not preview.navigation_enabled
        assert preview.body.document().toRawText() == cp.NOT_EXACT_TEXT


def test_the_text_of_the_real_engine_window_is_displayed_exactly(preview: ContextPreview) -> None:
    text = ("Se\u00f1ora " + ZWJ_FAMILY + " dijo\n" + NBSP + " " + COMBINING * 3 + ASTRAL + " fin. ") * 30
    start = text.index("dijo")
    anchor = CpRange(RevisionId(new_id()), sha256_text(text), CodePoint(start), CodePoint(start + 40))
    window = context_window(text, anchor, 50)
    context = QuotationContext(
        QuotationId(new_id()),
        DocumentId(new_id()),
        anchor.revision_id,
        1,
        True,
        anchor,
        text[anchor.start : anchor.end],
        window,
    )
    assert window.before.edge is not None
    assert window.after.edge is not None
    preview.show_context(context, "Doc", can_navigate=True)
    assert preview.source_text() == expected_raw_text(text[window.before.edge : window.after.edge])


# --- formatting -----------------------------------------------------------------------------------


@pytest.mark.parametrize("case", UNICODE_CASES)
def test_only_the_quotation_is_bold_and_underlined(preview: ContextPreview, case: str) -> None:
    before, quotation, after = UNICODE_CASES[case]
    preview.show_context(make_context(before, quotation, after), "Doc", can_navigate=True)
    assert runs(preview) == expected_runs(before, quotation, after)


@pytest.mark.parametrize(
    ("before", "after"),
    [("", ""), ("antes ", ""), ("", " despu\u00e9s"), ("", "\n"), ("\n", "")],
)
def test_empty_sides_leave_exactly_the_quotation_formatted(preview: ContextPreview, before: str, after: str) -> None:
    preview.show_context(make_context(before, "cita", after), "Doc", can_navigate=True)
    assert runs(preview) == expected_runs(before, "cita", after)
    assert preview.source_text() == expected_raw_text(before + "cita" + after)


def test_the_quotation_is_marked_by_weight_and_underline_together(preview: ContextPreview) -> None:
    preview.show_context(make_context("a ", "b", " c"), "Doc", can_navigate=True)
    [(first, quote, last)] = runs(preview)
    assert first == ("a ", False, False)
    assert quote == ("b", True, True)
    assert last == (" c", False, False)


# --- revisions and navigation ---------------------------------------------------------------------


def test_a_current_revision_is_labelled_and_navigable_when_the_caller_allows_it(preview: ContextPreview) -> None:
    preview.show_context(make_context(current=True, seq=3, start=10), "Entrevista 1", can_navigate=True)
    assert preview.range_line.text().startswith("Puntos de c\u00f3digo 10 a 17 (fin excluido)")
    assert "Revisi\u00f3n actual (n.\u00ba 3)" in preview.range_line.text()
    assert "anterior" not in preview.range_line.text()
    assert preview.navigation_enabled
    assert preview.go_button.accessibleDescription() == cp.GO_HINT_ENABLED


def test_the_caller_can_refuse_navigation_for_a_current_revision(preview: ContextPreview) -> None:
    preview.show_context(make_context(current=True), "Doc", can_navigate=False)
    assert preview.state is ContextPreviewState.CONTEXT
    assert not preview.navigation_enabled
    assert preview.go_button.accessibleDescription() == cp.GO_HINT_UNAVAILABLE


@pytest.mark.parametrize("allowed", [True, False])
def test_a_historical_revision_is_a_context_but_never_navigable(preview: ContextPreview, allowed: bool) -> None:
    preview.show_context(make_context(current=False, seq=1), "Doc", can_navigate=allowed)
    assert preview.state is ContextPreviewState.CONTEXT  # a normal result, not an error
    assert "Revisi\u00f3n anterior (n.\u00ba 1)" in preview.range_line.text()
    assert cp.HISTORICAL_NOTICE in preview.range_line.text()
    assert "Revisi\u00f3n actual" not in preview.range_line.text()
    assert not preview.navigation_enabled
    assert preview.go_button.accessibleDescription() == cp.GO_HINT_HISTORICAL
    preview.go_button.click()  # a disabled button does nothing
    assert preview.source_text() == "antes la cita despu\u00e9s"


def test_navigation_is_recomputed_for_every_context(preview: ContextPreview) -> None:
    seen: list[bool] = []
    for current in (True, False, True):
        preview.show_context(make_context(current=current), "Doc", can_navigate=True)
        seen.append(preview.navigation_enabled)
    preview.show_loading()
    seen.append(preview.navigation_enabled)
    assert seen == [True, False, True, False]


def test_the_buttons_emit_the_signals(preview: ContextPreview) -> None:
    go: list[int] = []
    back: list[int] = []
    preview.go_to_quotation_requested.connect(lambda: go.append(1))
    preview.back_to_attributes_requested.connect(lambda: back.append(1))
    preview.back_button.click()
    preview.go_button.click()  # disabled in the empty state
    assert (go, back) == ([], [1])
    preview.show_context(make_context(), "Doc", can_navigate=True)
    preview.go_button.click()
    preview.back_button.click()
    assert (go, back) == ([1], [1, 1])
    preview.show_loading()
    preview.go_button.click()
    preview.back_button.click()
    preview.show_failure("No se pudo.")
    preview.back_button.click()
    assert (go, back) == ([1], [1, 1, 1, 1])


def test_the_preview_itself_changes_nothing_when_a_button_is_used(preview: ContextPreview) -> None:
    context = make_context()
    preview.show_context(context, "Doc", can_navigate=True)
    before = (preview.source_text(), preview.state, preview.navigation_enabled)
    preview.go_button.click()
    preview.back_button.click()
    assert (preview.source_text(), preview.state, preview.navigation_enabled) == before


# --- the two sides and the splits -----------------------------------------------------------------


def test_an_unavailable_side_is_stated_and_has_no_text(preview: ContextPreview) -> None:
    context = make_context("", "cita", " resto", before_status=UNAVAILABLE)
    preview.show_context(context, "Doc", can_navigate=True)
    assert preview.source_text() == "cita resto"
    notes = preview.notes_line.text()
    assert "Antes: no disponible" in notes
    assert "Despu\u00e9s: 6 puntos de c\u00f3digo" in notes


def test_both_sides_unavailable_leave_only_the_quotation(preview: ContextPreview) -> None:
    context = make_context("", "solo la cita", "", before_status=UNAVAILABLE, after_status=UNAVAILABLE)
    preview.show_context(context, "Doc", can_navigate=True)
    assert preview.source_text() == "solo la cita"
    assert "Antes: no disponible \u00b7 Despu\u00e9s: no disponible" in preview.notes_line.text()
    assert runs(preview) == [[("solo la cita", True, True)]]


def test_an_available_side_without_text_is_not_reported_as_unavailable(preview: ContextPreview) -> None:
    preview.show_context(make_context("", "cita", ""), "Doc", can_navigate=True)
    assert "Antes: 0 puntos de c\u00f3digo" in preview.notes_line.text()
    assert "Despu\u00e9s: 0 puntos de c\u00f3digo" in preview.notes_line.text()
    assert "no disponible" not in preview.notes_line.text()


def test_an_unavailable_side_never_displays_text_even_if_a_dto_carried_some(preview: ContextPreview) -> None:
    context = make_context("", "cita", " resto", before_status=UNAVAILABLE)
    leaky = dataclasses.replace(
        context,
        window=dataclasses.replace(context.window, before=ContextSide(UNAVAILABLE, None, "NO DEBE VERSE")),
    )
    preview.show_context(leaky, "Doc", can_navigate=True)
    assert "NO DEBE VERSE" not in preview.body.document().toRawText()


@pytest.mark.parametrize("start", list(SplitStatus))
@pytest.mark.parametrize("end", list(SplitStatus))
def test_each_split_status_is_stated(preview: ContextPreview, start: SplitStatus, end: SplitStatus) -> None:
    preview.show_context(make_context(start_split=start, end_split=end), "Doc", can_navigate=True)
    notes = preview.notes_line.text()
    assert f"Inicio: {cp.SPLIT_TEXT[start]}" in notes
    assert f"Fin: {cp.SPLIT_TEXT[end]}" in notes
    assert preview.body.accessibleDescription().endswith(notes)
    assert cp.SPLIT_TEXT[SplitStatus.UNDETERMINED] == "sin determinar"
    assert "divide" in cp.SPLIT_TEXT[SplitStatus.SPLIT]
    assert "no divide" in cp.SPLIT_TEXT[SplitStatus.NOT_SPLIT]


def test_undetermined_is_neither_split_nor_not_split(preview: ContextPreview) -> None:
    preview.show_context(make_context(start_split=SplitStatus.UNDETERMINED), "Doc", can_navigate=True)
    start = preview.notes_line.text().split("Inicio: ")[1].split(" \u00b7 ")[0]
    assert start == "sin determinar"


# --- headers: long names --------------------------------------------------------------------------

LONG_NAME = "Entrevista con la participante n\u00famero siete sobre la cl\u00ednica " * 8


def test_a_long_document_name_is_elided_but_fully_available(qapp: QApplication, preview: ContextPreview) -> None:
    preview.resize(520, 150)
    preview.show()
    preview.show_context(make_context(), LONG_NAME, can_navigate=True)
    qapp.processEvents()
    full = f"{cp.TITLE} \u2014 {LONG_NAME}"
    assert preview.title_line.text() == full
    assert preview.title_line.accessibleName() == full
    assert preview.title_line.shown_text() != full
    assert preview.title_line.shown_text().endswith("\u2026")
    assert preview.title_line.fontMetrics().horizontalAdvance(preview.title_line.shown_text()) <= (
        preview.title_line.contentsRect().width()
    )
    assert preview.body.accessibleDescription().startswith(full)
    preview.close()


def test_the_name_never_widens_or_heightens_the_preview(preview: ContextPreview) -> None:
    preview.show_context(make_context(), "Doc", can_navigate=True)
    short = (preview.sizeHint(), preview.minimumSizeHint())
    preview.show_context(make_context(), LONG_NAME, can_navigate=True)
    assert (preview.sizeHint(), preview.minimumSizeHint()) == short


def test_the_name_is_a_literal_tooltip_not_markup(preview: ContextPreview) -> None:
    name = "<b>Entrevista</b> <img src='x.png'>"
    preview.show_context(make_context(), name, can_navigate=True)
    assert preview.title_line.accessibleName() == f"{cp.TITLE} \u2014 {name}"
    assert html.escape(name) in preview.title_line.toolTip()
    assert preview.title_line.textFormat() == Qt.TextFormat.PlainText


def test_a_blank_name_shows_only_the_title(preview: ContextPreview) -> None:
    preview.show_context(make_context(), "", can_navigate=True)
    assert preview.title_line.text() == cp.TITLE


def test_the_headers_stay_one_line_of_constant_height(preview: ContextPreview) -> None:
    heights = {line.height() for line in (preview.title_line, preview.range_line, preview.notes_line)}
    preview.show_context(make_context(), LONG_NAME, can_navigate=True)
    assert {line.height() for line in (preview.title_line, preview.range_line, preview.notes_line)} == heights
    assert len(heights) == 1


# --- long text and scrolling ----------------------------------------------------------------------


def test_a_long_text_scrolls_inside_the_body_and_does_not_grow_the_preview(
    qapp: QApplication, preview: ContextPreview
) -> None:
    preview.resize(520, 150)
    preview.show()
    preview.show_context(make_context("a ", "x", " b"), "Doc", can_navigate=True)
    qapp.processEvents()
    hints = (preview.sizeHint(), preview.minimumSizeHint())
    size = preview.size()
    quotation = "palabra larga " * 600 + "Z" * 3000  # also a run with no break opportunity
    preview.show_context(make_context("antes " * 30, quotation, " despu\u00e9s" * 30), "Doc", can_navigate=True)
    qapp.processEvents()
    assert preview.body.verticalScrollBar().maximum() > 0
    assert not preview.body.horizontalScrollBar().isVisible()
    assert preview.body.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert preview.size() == size
    assert (preview.sizeHint(), preview.minimumSizeHint()) == hints
    assert preview.source_text() == expected_raw_text("antes " * 30 + quotation + " despu\u00e9s" * 30)
    preview.close()


def test_the_caret_starts_at_the_quotation_and_a_new_context_scrolls_back_to_it(
    qapp: QApplication, preview: ContextPreview
) -> None:
    preview.resize(420, 130)
    preview.show()
    before = "antes de la cita " * 40
    preview.show_context(make_context(before, "LA CITA", " despu\u00e9s " * 40), "Doc", can_navigate=True)
    qapp.processEvents()
    cursor = preview.body.textCursor()
    assert cursor.position() == len(before)  # no surrogate or LF in this text: positions coincide here
    assert not cursor.hasSelection()
    assert preview.body.verticalScrollBar().value() > 0  # the quotation is in view, not the first line
    preview.show_loading()
    assert preview.body.verticalScrollBar().value() == 0
    assert preview.body.textCursor().position() == 0
    preview.close()


# --- keyboard and accessibility -------------------------------------------------------------------


def test_the_body_is_read_only_selectable_and_focusable(qapp: QApplication, preview: ContextPreview) -> None:
    body = preview.body
    assert isinstance(body, QPlainTextEdit)
    assert body.isReadOnly()
    flags = body.textInteractionFlags()
    assert flags & Qt.TextInteractionFlag.TextSelectableByMouse
    assert flags & Qt.TextInteractionFlag.TextSelectableByKeyboard
    assert not flags & Qt.TextInteractionFlag.TextEditable
    assert body.focusPolicy() in (Qt.FocusPolicy.StrongFocus, Qt.FocusPolicy.TabFocus | Qt.FocusPolicy.ClickFocus)
    assert body.tabChangesFocus()  # Tab leaves the text for the buttons
    preview.show_context(make_context("a ", "bc", " d"), "Doc", can_navigate=True)
    preview.show()
    preview.activateWindow()
    qapp.processEvents()
    preview.focus_text()
    qapp.processEvents()
    assert body.hasFocus()
    QTest.keyClick(body, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert body.textCursor().hasSelection()
    assert body.textCursor().selection().toPlainText() == "a bc d"
    QTest.keyClick(body, Qt.Key.Key_X)  # typing changes nothing
    QTest.keyClick(body, Qt.Key.Key_Delete)
    assert preview.source_text() == "a bc d"
    preview.close()


def test_the_keyboard_can_select_text_by_moving(qapp: QApplication, preview: ContextPreview) -> None:
    preview.show_context(make_context("", "abcd", ""), "Doc", can_navigate=True)
    preview.show()
    preview.activateWindow()
    preview.focus_text()
    qapp.processEvents()
    QTest.keyClick(preview.body, Qt.Key.Key_Home, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(preview.body, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    QTest.keyClick(preview.body, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    assert preview.body.textCursor().selection().toPlainText() == "ab"
    preview.close()


def test_showing_a_state_never_takes_the_focus(qapp: QApplication) -> None:
    host = QWidget()
    other = QPlainTextEdit(host)
    preview = ContextPreview(host)
    host.show()
    host.activateWindow()
    other.setFocus()
    qapp.processEvents()
    for action in (preview.show_loading, lambda: preview.show_failure("x"), preview.show_empty):
        action()
        assert not preview.body.hasFocus()
    preview.show_context(make_context(), "Doc", can_navigate=True)
    assert not preview.body.hasFocus()
    host.close()


def test_the_buttons_have_meaningful_accessible_names_and_descriptions(preview: ContextPreview) -> None:
    assert preview.go_button.text() == preview.go_button.accessibleName() == "Ir a la cita"
    assert preview.back_button.text() == preview.back_button.accessibleName() == "Volver a atributos"
    assert preview.back_button.accessibleDescription() == cp.BACK_HINT
    assert preview.go_button.accessibleDescription() == cp.GO_HINT_NO_QUOTATION
    assert preview.accessibleName() == cp.TITLE
    preview.show_context(make_context(current=False), "Doc", can_navigate=True)
    assert preview.go_button.accessibleName() == "Ir a la cita"
    assert preview.go_button.accessibleDescription() == cp.GO_HINT_HISTORICAL
    assert preview.go_button.toolTip() == cp.GO_HINT_HISTORICAL


def test_the_body_is_named_for_what_it_holds(preview: ContextPreview) -> None:
    assert preview.body.accessibleName() == cp.BODY_ACCESSIBLE_EMPTY
    preview.show_loading()
    assert preview.body.accessibleName() == cp.BODY_ACCESSIBLE_LOADING
    preview.show_context(make_context("previo ", "FRASE UNICA", " final", start=7), "Doc", can_navigate=True)
    assert preview.body.accessibleName() == cp.BODY_ACCESSIBLE_CONTEXT
    description = preview.body.accessibleDescription()
    for fragment in ("Doc", "Puntos de c\u00f3digo 7 a 18", "Revisi\u00f3n actual", "Antes:", "Fin:"):
        assert fragment in description
    assert not any(word in description for word in ("FRASE", "previo", "final"))  # research text: the body only


def test_the_tab_order_is_text_then_go_then_back(qapp: QApplication) -> None:
    host = QWidget()
    preview = ContextPreview(host)
    host.show()
    host.activateWindow()
    preview.show_context(make_context(), "Doc", can_navigate=True)
    preview.focus_text()
    qapp.processEvents()
    order: list[QWidget | None] = []
    for _ in range(3):
        focused = QApplication.focusWidget()
        assert focused is not None
        order.append(focused)
        QTest.keyClick(focused, Qt.Key.Key_Tab)
    assert order == [preview.body, preview.go_button, preview.back_button]
    host.close()


# --- geometry -------------------------------------------------------------------------------------


def test_the_size_hints_fit_the_bottom_area(preview: ContextPreview) -> None:
    for show in (
        preview.show_empty,
        preview.show_loading,
        lambda: preview.show_failure("x " * 200),
        lambda: preview.show_context(make_context(), LONG_NAME, can_navigate=True),
    ):
        show()
        assert 0 < preview.minimumSizeHint().height() <= 110, preview.minimumSizeHint()
        assert 0 < preview.sizeHint().height() <= 180, preview.sizeHint()
        assert preview.minimumSizeHint().height() <= preview.sizeHint().height()


def test_the_width_is_never_fixed_or_driven_by_the_content(preview: ContextPreview) -> None:
    assert preview.minimumWidth() == 0
    assert preview.maximumWidth() == 16777215
    assert preview.minimumHeight() == 0
    assert preview.maximumHeight() == 16777215
    buttons = preview.go_button.sizeHint().width() + preview.back_button.sizeHint().width()
    narrow = preview.minimumSizeHint().width()
    assert narrow <= buttons + 60  # the two buttons, their spacing and the margins: nothing else asks for width
    preview.show_context(make_context("x" * 500, "y" * 5000, "z" * 500), LONG_NAME * 3, can_navigate=True)
    assert preview.minimumSizeHint().width() == narrow
    assert preview.body.sizeHint().width() == 0
    assert preview.body.minimumSizeHint().width() == 0


def test_the_preview_fits_a_110_pixel_area_without_clipping_its_rows(qapp: QApplication) -> None:
    host = QWidget()
    preview = ContextPreview(host)
    preview.setGeometry(0, 0, 640, 110)
    host.resize(640, 110)
    host.show()
    preview.show_context(make_context("a " * 100, "b " * 30, "c " * 100), "Doc", can_navigate=True)
    qapp.processEvents()
    rows = (preview.title_line, preview.range_line, preview.notes_line, preview.body)
    for widget in (*rows, preview.go_button, preview.back_button):
        assert widget.isVisible()
        assert preview.rect().contains(widget.geometry()), widget.objectName()
    assert preview.body.height() >= 28
    assert preview.body.height() > 0
    host.close()


def test_the_preview_is_embedded_and_opens_no_window_of_its_own(qapp: QApplication) -> None:
    host = QWidget()
    preview = ContextPreview(host)
    host.show()
    qapp.processEvents()
    before = {id(w) for w in QApplication.topLevelWidgets() if w.isVisible()}
    for action in (preview.show_loading, lambda: preview.show_failure("x"), preview.show_empty):
        action()
    preview.show_context(make_context(current=False), LONG_NAME, can_navigate=True)
    preview.go_button.click()
    preview.back_button.click()
    qapp.processEvents()
    assert {id(w) for w in QApplication.topLevelWidgets() if w.isVisible()} == before
    assert not preview.isWindow()
    assert preview.parent() is host
    host.close()
