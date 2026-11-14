"""Window geometry with the document filter (Stage A7.6; offscreen, synthetic data only).

The filter adds a header row to the **Documentos** navigator (title, one-line summary, **Filtros** button) and hides
rows of the list. These tests keep three promises. First, that row adds **no minimum-width pressure**: with it, the
window's, the splitters' and the navigator's minimum width hints equal those without it, however long the summary text
is, and it cannot raise the window's minimum height (the right column's minimum is the larger one). Second, with a
window created at its target size (1024 x 576, 1100 x 520, 1280 x 720: the *actual* size is read back, never assumed),
applying, changing and clearing a filter never changes the window width or the text viewport width, and a late
quotation of a document the filter excludes is still visible with its exact UTF-16 position. Third, the pre-existing
shrink-then-grow behaviour (A7.5 geometry finding 1, "G1") is **not** claimed fixed: the same resize-after-open
navigation sequence is run with and without an active filter and must behave identically, whatever G1 does.
"""

import dataclasses
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication, QSplitter, QWidget
from tests.ui.test_ui_a7_geometry import assert_visible, go_to, open_populated, populate, pump, show
from tests.ui.test_ui_navigation_visibility import Built, build_project

from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.document_filter import DocumentFilter
from aspicioqda.domain.ids import DocumentGroupId, DocumentId
from aspicioqda.ui import messages
from aspicioqda.ui.filter_dialog import ElidedLabel
from aspicioqda.ui.main_window import ID_ROLE, MainWindow

SIZES = [(1024, 576), (1100, 520), (1280, 720)]


@dataclasses.dataclass
class Populated:
    built: Built
    only_short: DocumentGroupId  # a group holding only the short document: the filter that excludes the long one
    both: DocumentGroupId


@pytest.fixture(scope="module")
def populated(tmp_path_factory: pytest.TempPathFactory) -> Populated:
    folder = tmp_path_factory.mktemp("geometria_filtro")
    built = build_project(folder)
    populate(built.path, built)
    opened = ProjectSession.open(built.path)
    assert isinstance(opened, SessionOpened)
    try:
        only_short = create_document_group(opened.session, "Solo corto")
        set_group_members(opened.session, only_short, expected_members=(), members=[DocumentId(built.short_id)])
        both = create_document_group(opened.session, "Ambos")
        set_group_members(
            opened.session, both, expected_members=(), members=[DocumentId(built.short_id), DocumentId(built.long_id)]
        )
    finally:
        opened.session.close()
    return Populated(built, only_short, both)


def size_of(window: MainWindow) -> tuple[int, int, int]:
    """The width of the window as it really is, and of the text viewport (never the requested size), and its height."""
    return window.width(), window.text_view.viewport().width(), window.height()


def hint_set(window: MainWindow) -> dict[str, tuple[int, int]]:
    central = window.centralWidget()
    assert central is not None
    outer, inner = central.findChildren(QSplitter)[0], central.findChildren(QSplitter)[1]
    left = window.documents.parentWidget()
    assert left is not None
    right = window.coded_quotations.parentWidget()
    assert right is not None

    def pair(widget: QWidget) -> tuple[int, int]:
        return widget.minimumSizeHint().width(), widget.minimumSizeHint().height()

    return {
        "window": pair(window),
        "central": pair(central),
        "outer splitter": pair(outer),
        "inner splitter": pair(inner),
        "navigator": pair(left),
        "right column": pair(right),
    }


def filter_row_widgets(window: MainWindow) -> list[QWidget]:
    left = window.documents.parentWidget()
    assert left is not None
    heading = [w for w in left.findChildren(ElidedLabel) if w is not window.filter_summary]
    assert len(heading) == 1
    return [heading[0], window.filter_summary, window.filter_button]


# --- the header row adds no minimum-width pressure --------------------------------------------------------------------


@pytest.mark.parametrize("size", SIZES)
def test_the_filter_header_row_adds_no_minimum_width_or_window_minimum(
    window: MainWindow, qapp: QApplication, size: tuple[int, int]
) -> None:
    window.resize(*size)
    window.show()
    pump(qapp, lambda: window.isVisible())
    with_row = hint_set(window)
    for widget in filter_row_widgets(window):
        widget.hide()  # the navigator as it was without the row (its heading was a plain label narrower than the rest)
    without_row = hint_set(window)
    for widget in filter_row_widgets(window):
        widget.show()
    assert hint_set(window) == with_row
    for name in ("window", "central", "outer splitter", "inner splitter"):
        assert with_row[name] == without_row[name], (name, with_row[name], without_row[name])
    assert with_row["navigator"][0] == without_row["navigator"][0]  # not one pixel of extra minimum width
    assert with_row["navigator"][1] <= with_row["right column"][1], with_row  # the row never decides the min height


@pytest.mark.parametrize("size", SIZES)
def test_a_very_long_summary_changes_no_hint_and_no_size(
    window: MainWindow, qapp: QApplication, size: tuple[int, int]
) -> None:
    window.resize(*size)
    window.show()
    pump(qapp, lambda: window.isVisible())
    before_hints, before_size = hint_set(window), size_of(window)
    for text in ("x" * 20, "Filtro activo: " + "grupo muy largo; " * 60, "\u00c1" * 600):
        window.filter_summary.set_content(text, "detalle " * 200)
        for _ in range(3):
            qapp.processEvents()
        assert hint_set(window) == before_hints
        assert size_of(window) == before_size
    assert (
        window.filter_summary.height() == window.filter_summary.minimumHeight() == window.filter_summary.maximumHeight()
    )


# --- a window created at its target size ------------------------------------------------------------------------------


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("fraction", [0.5, 0.999])
def test_applying_changing_and_clearing_a_filter_never_changes_the_geometry_and_a_late_target_stays_visible(
    window: MainWindow,
    qapp: QApplication,
    prompts: Any,
    populated: Populated,
    size: tuple[int, int],
    fraction: float,
) -> None:
    built = populated.built
    open_populated(window, prompts, qapp, built, size)
    requested, actual = size, (window.width(), window.height())
    assert actual[0] >= min(requested[0], window.minimumSizeHint().width())  # the size that really exists is measured
    show(window, qapp, built.short_id)
    # The baseline is the window as fully populated as the rest of the test will make it: the counts label of the code
    # list is word-wrapped, so its first non-empty text can raise the window's minimum height by one pixel natively
    # (571 -> 572 at 1100 x 520, a known minor product behaviour), which is not an effect of the filter. A code is
    # selected first, so that every later difference is one the filter caused.
    assert window.codes.select_code(built.code)
    pump(qapp, lambda: window.idle and window.coded_quotations.count() > 0)
    for _ in range(3):
        qapp.processEvents()  # the label's new height and the window's re-layout are posted events
    populated_size = size_of(window)
    for _ in range(3):
        qapp.processEvents()
    base = size_of(window)
    assert base == populated_size  # the populated baseline is stable by itself, before any filter is applied
    for criteria in (
        DocumentFilter(frozenset({populated.only_short})),  # excludes the long document
        DocumentFilter(frozenset({populated.both})),
        DocumentFilter(frozenset({populated.only_short, populated.both})),
        DocumentFilter(),  # cleared
    ):
        if criteria.is_empty:
            window.action_clear_filter.trigger()
        else:
            prompts.filter_choices.append(criteria)
            window.action_filter_documents.trigger()
        pump(qapp, lambda: window.idle)
        for _ in range(3):
            qapp.processEvents()
        assert size_of(window) == base, (criteria, size_of(window), base)
    prompts.filter_choices.append(DocumentFilter(frozenset({populated.only_short})))
    window.action_filter_documents.trigger()
    pump(qapp, lambda: window.idle and window._filter_state == "ready")
    start, end = go_to(window, qapp, built, fraction)  # the long document is excluded: it opens as "Fuera del filtro"
    assert_visible(window, start, end)
    assert size_of(window) == base
    long_row = next(
        r for r in range(window.documents.count()) if window.documents.item(r).data(ID_ROLE) == built.long_id
    )
    assert window.documents.item(long_row).text().endswith(messages.OUTSIDE_FILTER)
    assert not window.documents.isRowHidden(long_row)
    window.action_clear_filter.trigger()
    pump(qapp, lambda: window.idle)
    assert_visible(window, start, end)
    assert size_of(window) == base


# --- resize after opening: the pre-existing behaviour is compared, not claimed fixed -------------------------------


@dataclasses.dataclass
class Sequence:
    created: tuple[int, int, int]
    opened: tuple[int, int, int]
    resized: tuple[int, int, int]
    navigated: tuple[int, int, int]


def run_resize_sequence(
    window: MainWindow, qapp: QApplication, prompts: Any, populated: Populated, *, filtered: bool
) -> Sequence:
    built = populated.built
    window.resize(1280, 720)
    window.show()
    pump(qapp, lambda: window.isVisible())
    created = size_of(window)
    prompts.open = built.path
    window.action_open.trigger()
    pump(qapp, lambda: window.idle and window.documents.count() == 2)
    show(window, qapp, built.short_id)
    opened = size_of(window)
    if filtered:
        prompts.filter_choices.append(DocumentFilter(frozenset({populated.only_short})))
        window.action_filter_documents.trigger()
        pump(qapp, lambda: window.idle and window._filter_state == "ready")
    window.resize(1100, 520)  # shrink after the project opened: A7.5 geometry finding 1 ("G1")
    for _ in range(5):
        qapp.processEvents()
    resized = size_of(window)
    go_to(window, qapp, built, 0.999)
    for _ in range(5):
        qapp.processEvents()
    return Sequence(created, opened, resized, size_of(window))


@pytest.fixture
def second_window(qapp: QApplication, prompts: Any) -> Iterator[MainWindow]:
    other = MainWindow(prompts=prompts)
    yield other
    other.close()
    assert other.worker.isFinished()
    other.deleteLater()
    qapp.processEvents()


def test_the_resize_after_open_sequence_behaves_the_same_with_and_without_an_active_filter(
    window: MainWindow, qapp: QApplication, prompts: Any, populated: Populated, tmp_path: Path
) -> None:
    plain = run_resize_sequence(window, qapp, prompts, populated, filtered=False)
    window.close()
    assert window.worker.isFinished()
    other = MainWindow(prompts=prompts)
    try:
        filtered = run_resize_sequence(other, qapp, prompts, populated, filtered=True)
    finally:
        other.close()
        assert other.worker.isFinished()
        other.deleteLater()
    assert filtered == plain, (plain, filtered)  # the filter changes nothing about whatever the layout does
    grew = plain.navigated[0] > plain.resized[0]
    # G1 is documented, not fixed: record whether the baseline defect showed up in this run (no assertion on it)
    print(f"G1 shrink-then-grow observed in this run: {grew} ({plain.resized[0]} -> {plain.navigated[0]})")
