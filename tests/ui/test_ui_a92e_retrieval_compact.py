"""Stage A9.2e: the retrieval panel stays compact in its narrow right column (offscreen, synthetic data).

Presentation only. The whole sentences (the counts, the criteria summary) stay what ``text()``, the tooltip and the
accessible name say, exactly as A9.2c1 specified; what is *painted* while a filter is active is one line each, with an
abridgement where the whole sentence does not fit. Without a filter the counts are the Stage 6b wrapped text, unchanged.
The native Windows measurements (the real font and column width) are in ``tools/gui_geometry_a92d.py``; offscreen the
fonts differ, so these tests check relations (never pixel values) and the exact texts.
"""

import math
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics, QFontMetricsF
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from tests.ui.test_ui_a7_geometry import pump
from tests.ui.test_ui_a76_geometry import SIZES, hint_set, size_of
from tests.ui.test_ui_a92c1_retrieval_filter import (
    NORTE_ON,
    UNFILTERED_OFF,
    UNFILTERED_ON,
    Env,
    Info,
    Wait,
    build,
    ids_of,
    state_of,
)

from aspicioqda.ui import messages
from aspicioqda.ui.main_window import MainWindow, _AbridgedLabel

O = chr(0xF3)  # noqa: E741 - the letter o with an acute accent


@pytest.fixture
def info(tmp_path: Any) -> Info:
    return build(tmp_path)


@pytest.fixture
def env(window: MainWindow, prompts: Any, wait: Wait, info: Info) -> Env:
    e = Env(window, prompts, wait, info)
    e.open()
    return e


def turns(qapp: QApplication, count: int = 6) -> None:
    for _ in range(count):
        qapp.processEvents()


def title_of(window: MainWindow) -> _AbridgedLabel:
    row = window.retrieval_filter_summary.parentWidget()
    assert row is not None and row.layout() is not None
    title = row.layout().itemAt(0).widget()  # type: ignore[union-attr]
    assert isinstance(title, _AbridgedLabel)
    return title


# --- the unfiltered counts are untouched ------------------------------------------------------------------------------


def test_without_a_filter_the_counts_are_the_stage_6b_wrapped_text_exactly(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    assert env.counts() == UNFILTERED_OFF and w.coded_counts.wordWrap()
    env.include(True)
    label = w.coded_counts
    assert env.counts() == UNFILTERED_ON and label.wordWrap()
    assert label.shown_text() == UNFILTERED_ON  # nothing is abridged, nothing is hidden
    assert label.toolTip() == "" and label.accessibleName() == ""  # the label never needed a separate description
    assert label.hasHeightForWidth()  # its height depends on its width, as it always did


# --- the filtered counts: one line, the whole sentence everywhere else -----------------------------------------------


def test_with_a_filter_the_counts_are_one_abridged_line_and_the_whole_sentence_is_text_tooltip_and_accessible_name(
    env: Env,
) -> None:
    w = env.window
    env.code("Raiz")
    env.include(True)
    env.apply(env.norte())
    label = w.coded_counts
    assert env.counts() == NORTE_ON  # the exact A9.2c1 sentence, every figure in it
    assert label.toolTip() == label.accessibleName() == NORTE_ON
    for figure in (
        "Citas con filtro: 4 de 6 sin filtro",
        "directas: 2",
        f"solo por subc{O}digos: 2",
        "Codificaciones coincidentes: 5",
        "Documentos en el filtro: 2 de 3",
    ):
        assert figure in label.accessibleName(), figure  # nothing needed by assistive technology is abridged away
    abridged = messages.filtered_retrieval_counts_abridged(
        messages.FilteredRetrievalCounts(
            messages.RetrievalCounts(4, 0, 0, 0, False, True),
            unfiltered_total=6,
            documents_in_scope=2,
            documents_total=3,
        )
    )
    assert abridged == "Citas: 4 de 6 \u00b7 Documentos: 2 de 3"
    assert not label.wordWrap() and not label.hasHeightForWidth()  # one line; its height does not depend on its width
    shown = label.shown_text()
    assert shown != NORTE_ON and "\n" not in shown
    wide = QFontMetrics(label.font()).horizontalAdvance(abridged)
    if label.contentsRect().width() >= wide:
        assert shown == abridged
    else:
        assert shown.endswith("\u2026") and abridged.startswith(shown.rstrip("\u2026"))


def test_the_abridged_counts_name_the_quotations_and_the_documents_and_keep_the_empty_and_category_cases() -> None:
    assert (
        messages.filtered_retrieval_counts_abridged(
            messages.FilteredRetrievalCounts(
                messages.RetrievalCounts(2, 0, 0, 0, False, True),
                unfiltered_total=14,
                documents_in_scope=1,
                documents_total=6,
            )
        )
        == "Citas: 2 de 14 \u00b7 Documentos: 1 de 6"
    )
    empty = messages.filtered_retrieval_counts_abridged(
        messages.FilteredRetrievalCounts(
            messages.RetrievalCounts(0, 0, 0, 0, False, True),
            unfiltered_total=14,
            documents_in_scope=0,
            documents_total=6,
        )
    )
    assert empty == "Ninguna cita cumple el filtro (0 de 14)"  # a valid empty state says so first
    category = messages.filtered_retrieval_counts_abridged(
        messages.FilteredRetrievalCounts(
            messages.RetrievalCounts(0, 0, 0, 0, False, False),
            unfiltered_total=3,
            documents_in_scope=1,
            documents_total=3,
        )
    )
    assert category.endswith(messages.CATEGORY_NOT_APPLIED)
    assert "error" not in empty.lower()  # an empty result and a failure never read alike


def test_an_empty_result_and_a_failed_retrieval_stay_distinguishable_in_the_compact_presentation(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    banner = (w.banner_kind, w.banner.text())
    env.apply(env.nobody())  # valid, no quotations
    assert state_of(w) == "ready" and ids_of(w) == [] and (w.banner_kind, w.banner.text()) == banner
    assert w.coded_counts.text().startswith("Ninguna cita cumple el filtro.")
    assert w.coded_counts.shown_text().startswith("Ninguna cita cumple el filtro")
    assert w.retrieval_filter_summary.text() == "Filtro activo: grupo \u00abVacio\u00bb"
    env.apply(env.unknown_group())  # a failure
    assert state_of(w) == "failed" and ids_of(w) == []
    assert w.coded_counts.text() == "" and w.coded_counts.toolTip() == "" and w.coded_counts.accessibleName() == ""
    assert w.coded_counts.wordWrap()  # a cleared panel is back in its ordinary presentation
    assert w.retrieval_filter_summary.accessibleName() == messages.RETRIEVAL_FILTER_FAILED
    assert w.banner_kind == "refusal" and w.banner.text().endswith(messages.RETRIEVAL_FILTER_FAILED)


def test_clearing_the_filter_gives_back_the_wrapped_unfiltered_counts(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.include(True)
    env.apply(env.norte())
    assert not w.coded_counts.wordWrap()
    w.clear_retrieval_filter()
    env.settle()
    label = w.coded_counts
    assert env.counts() == UNFILTERED_ON and label.wordWrap() and label.toolTip() == "" and label.accessibleName() == ""
    assert label.shown_text() == UNFILTERED_ON and w.retrieval_filter_summary.text() == ""


# --- the heading row: the title is never cut, the summary never loses its state word --------------------------------


def test_the_title_asks_for_its_width_rounded_up_so_it_is_never_elided_at_that_width(
    window: MainWindow, qapp: QApplication
) -> None:
    window.show()
    pump(qapp, lambda: window.isVisible())
    title = title_of(window)
    advance = QFontMetricsF(title.font()).horizontalAdvance(title.text())
    assert title.sizeHint().width() >= math.ceil(advance)  # the old hint truncated a fractional advance
    title.resize(title.sizeHint().width(), title.height())
    assert title.shown_text() == title.text() == "Citas codificadas"
    assert title.minimumSizeHint().width() == 0  # it can still shrink: no minimum width was added


def test_the_summary_paints_the_whole_sentence_when_it_fits_and_the_state_alone_when_it_does_not(
    qapp: QApplication,
) -> None:
    label = _AbridgedLabel("")
    whole = "Filtro activo: 3 documentos, 1 grupo"
    full = "Filtro de citas activo: 3 documentos, 1 grupo"
    label.set_abridged(whole, "Filtro activo", full)
    assert label.text() == whole and label.toolTip() == label.accessibleName() == full
    metrics = QFontMetrics(label.font())
    label.resize(metrics.horizontalAdvance(whole) + 4, label.height())
    assert label.shown_text() == whole  # room enough: the criteria are readable
    label.resize(metrics.horizontalAdvance("Filtro activo") + 4, label.height())
    assert label.shown_text() == "Filtro activo"  # no room: the state, whole, not "Filtro activo: 3 do..."
    label.resize(metrics.horizontalAdvance("Filtro") + 2, label.height())
    assert label.shown_text().endswith("\u2026") and "Filtro activo".startswith(label.shown_text().rstrip("\u2026"))
    assert label.text() == whole and label.accessibleName() == full  # what is painted never changes what is held
    label.set_abridged("", "", "")
    assert label.shown_text() == "" and label.toolTip() == "" and label.accessibleName() == ""


def test_every_state_of_the_summary_has_its_own_short_text_and_the_whole_sentences_are_unchanged() -> None:
    ready = messages.retrieval_filter_summary_abridged("ready", 1, 1, 0)
    pending = messages.retrieval_filter_summary_abridged("pending", 1, 1, 0)
    failed = messages.retrieval_filter_summary_abridged("failed", 1, 1, 0)
    assert (ready, pending, failed) == ("Filtro activo", "Actualizando\u2026", "Filtro con error")
    assert messages.retrieval_filter_summary_abridged("ready", 0, 0, 0) == ""  # no criteria: nothing to say
    assert messages.retrieval_filter_summary_text("ready", 3, 1, 0) == "Filtro activo: 3 documentos, 1 grupo"
    assert messages.retrieval_filter_summary_text("failed", 3, 1, 0) == messages.RETRIEVAL_FILTER_FAILED_SHORT
    assert messages.retrieval_filter_summary_text("pending", 3, 1, 0) == messages.RETRIEVAL_FILTER_UPDATING


def test_the_summary_in_the_window_keeps_its_whole_sentence_for_every_state(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.sur())
    label = w.retrieval_filter_summary
    assert (
        label.text() == "Filtro activo: grupo \u00abSur\u00bb"
        and label.accessibleName() == "Filtro de citas activo: 1 grupo"
    )
    env.apply(env.unknown_group())
    assert label.text() == messages.RETRIEVAL_FILTER_FAILED_SHORT and label.accessibleName() == (
        messages.RETRIEVAL_FILTER_FAILED
    )
    w.clear_retrieval_filter()
    env.settle()
    assert label.text() == "" and label.accessibleName() == "" and label.shown_text() == ""


# --- geometry: the corrected presentation never takes room from the list, never adds width ---------------------------


def right_column(window: MainWindow) -> QWidget:
    right = window.coded_quotations.parentWidget()
    assert right is not None
    return right


@pytest.mark.parametrize("size", SIZES)
def test_a_filter_takes_no_more_height_than_the_unfiltered_counts_and_never_changes_widths_or_hints(
    window: MainWindow, prompts: Any, wait: Wait, info: Info, qapp: QApplication, size: tuple[int, int]
) -> None:
    window.resize(*size)
    window.show()
    env = Env(window, prompts, wait, info)
    env.open()
    window.show_retrieval_tab()
    pump(qapp, lambda: window.isVisible())
    env.code("Raiz")
    env.include(True)  # the wrapped state: the panel of A9.2d, and the most the unfiltered counts ever take
    turns(qapp)
    right = right_column(window)
    heading = window.retrieval_filter_summary.parentWidget()
    assert heading is not None
    window_before, hints_before = size_of(window), hint_set(window)
    counts_before, list_before = window.coded_counts.height(), window.coded_quotations.height()
    preferred_before, heading_before = right.sizeHint(), heading.size()
    for criteria in (env.norte(), env.nobody(), env.only("Uno", "Dos", "Tres")):
        env.apply(criteria)
        turns(qapp)
        label = window.coded_counts
        one_line = label.sizeHint().height()
        assert label.height() == one_line == label.minimumSizeHint().height(), criteria  # exactly one line
        assert label.height() <= counts_before, criteria  # never more than the unfiltered counts took
        assert window.coded_quotations.height() >= list_before, criteria  # the list never loses height
        assert size_of(window) == window_before, criteria  # the window and the text viewport do not move
        assert hint_set(window) == hints_before, criteria  # no minimum hint moves
        assert right.sizeHint().width() <= preferred_before.width(), criteria  # no more preferred width
        assert right.sizeHint().height() <= preferred_before.height(), criteria  # and no preferred height
        assert heading.size() == heading_before, criteria  # the heading row keeps its size


@pytest.mark.parametrize("size", SIZES)
def test_the_one_line_counts_never_ask_for_width_whatever_they_say(
    window: MainWindow, prompts: Any, wait: Wait, info: Info, qapp: QApplication, size: tuple[int, int]
) -> None:
    window.resize(*size)
    window.show()
    env = Env(window, prompts, wait, info)
    env.open()
    window.show_retrieval_tab()
    pump(qapp, lambda: window.isVisible())
    env.code("Raiz")
    env.apply(env.norte())
    label = window.coded_counts
    assert label.sizeHint().width() == 0 and label.minimumSizeHint().width() == 0
    hints = hint_set(window)
    label.show_counts("x" * 600, "y" * 300)  # a text far wider than any column, in the same presentation
    qapp.processEvents()
    assert hint_set(window) == hints and label.shown_text() != "y" * 300 and label.height() == label.sizeHint().height()
    assert label.contentsRect().width() <= (right_column(window).width())


def test_the_label_is_a_plain_label_for_everything_else(window: MainWindow) -> None:
    label = window.coded_counts
    assert isinstance(label, QLabel) and label.objectName() == "codedCounts"
    assert label.alignment() & Qt.AlignmentFlag.AlignLeft
