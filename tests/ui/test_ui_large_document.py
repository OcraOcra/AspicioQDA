"""Stage 6a: the viewer on the large synthetic project (offscreen Qt; real worker thread; synthetic data only).

What these tests verify, and what they do not: the displayed text, the selection/position bridge, the 5,000
``ExtraSelection`` ranges (their ranges, not their painted pixels, except for the one pixel check in the navigation
test), scrolling to and visibility of quotations, cross-document navigation, shutdown during a large load and reopening.
Offscreen rendering is not native rendering: timings and visual quality are measured separately by
``tools/viewer_benchmark.py`` and the Stage 6a evidence. Group: ``large`` (its own explicit gate step).
"""

import bisect
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from PySide6.QtCore import QRect, QTimer
from PySide6.QtGui import QColor, QImage, QTextCursor
from PySide6.QtWidgets import QApplication, QListWidget, QPlainTextEdit

from aspicioqda.app import queries
from aspicioqda.app.queries import RevisionText
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.offsets import CpRange
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.ui import messages
from aspicioqda.ui import worker as worker_module
from aspicioqda.ui.main_window import HIGHLIGHT_SELECTED, ID_ROLE, MainWindow, QtPrompts
from aspicioqda.ui.text_bridge import DisplayedDocument, SelectionRefused, expected_raw_text

pytestmark = pytest.mark.large

LONG = 240.0  # seconds: a 1.9 M code point document is loaded, laid out and highlighted inside these waits


def pump(app: QApplication, predicate: Callable[[], bool], timeout: float = LONG) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("condition not reached in time")
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()


class OpenOnly(QtPrompts):
    """Real prompts class whose only scripted answer is the project to open."""

    def __init__(self) -> None:
        self.path: Path | None = None

    def open_project(self, parent: Any) -> Path | None:
        return self.path


def open_in(window: MainWindow, prompts: Any, app: QApplication, path: Path) -> None:
    prompts.path = prompts.open = path
    window.action_open.trigger()
    pump(app, lambda: window.idle)
    assert window.status_label.text().startswith("Proyecto abierto"), window.banner.text()


def show_document(window: MainWindow, app: QApplication, document_id: str) -> DisplayedDocument:
    """Select the document in the list and wait until it is displayed and every request has settled."""
    binding = window._binding
    if binding is None or binding.document_id != document_id or not window.idle:
        row = next(r for r in range(window.documents.count()) if window.documents.item(r).data(ID_ROLE) == document_id)
        if window.documents.currentRow() == row:
            window._document_selected(window.documents.item(row), None)
        else:
            window.documents.setCurrentRow(row)
        pump(app, lambda: window.idle and window._binding is not None and window._binding.document_id == document_id)
    assert window._binding is not None
    return window._binding


def u16_pairs(lc: ModuleType, text: str, ranges: list[tuple[int, int]]) -> Counter[tuple[int, int]]:
    oracle = lc.utf16_positions(text, {p for r in ranges for p in r})
    return Counter((oracle[s], oracle[e]) for s, e in ranges)


def drawn(window: MainWindow) -> list[tuple[int, int, bool]]:
    return [
        (s.cursor.selectionStart(), s.cursor.selectionEnd(), s.format.background().color() == HIGHLIGHT_SELECTED)
        for s in window.text_view.extraSelections()
    ]


def select_row(widget: QListWidget, identifier: str) -> None:
    for row in range(widget.count()):
        if widget.item(row).data(ID_ROLE) == identifier:
            widget.setCurrentRow(row)
            return
    raise AssertionError("row not found")


def emphasis_share(image: QImage, x0: int, x1: int, top: int, height: int) -> tuple[float, int]:
    """The fraction of non-text background pixels in the box that have the emphasis colour, and their count."""
    expected = (HIGHLIGHT_SELECTED.red(), HIGHLIGHT_SELECTED.green(), HIGHLIGHT_SELECTED.blue())
    minimum_sum = 0.8 * sum(expected)
    emphasis = other = 0
    for x in range(x0, x1):
        for y in range(top, top + height):
            c = QColor(image.pixel(x, y))
            if c.red() + c.green() + c.blue() < minimum_sum:
                continue  # a glyph pixel
            if all(abs(have - want) <= 7 for have, want in zip((c.red(), c.green(), c.blue()), expected, strict=True)):
                emphasis += 1
            else:
                other += 1
    return emphasis / max(1, emphasis + other), emphasis


def lock_is_free(path: Path) -> bool:
    with acquire_project_lock(path, retry_seconds=0):
        return True


# --- a window on the large project, shared by the read-only tests ----------------------------------


@pytest.fixture(scope="module")
def shared_copy(lp: ModuleType, large_project: Any, tmp_path_factory: pytest.TempPathFactory) -> Path:
    copied: Path = lp.copy_closed_project(large_project.path, tmp_path_factory.mktemp("ui_shared") / "copia")
    return copied


@pytest.fixture(scope="module")
def shared(qapp: QApplication, shared_copy: Path) -> Iterator[MainWindow]:
    prompts = OpenOnly()
    window = MainWindow(prompts=prompts)
    window.resize(1100, 520)
    window.show()
    open_in(window, prompts, qapp, shared_copy)
    yield window
    window.close()
    assert window.worker.isFinished()
    window.deleteLater()
    qapp.processEvents()


def plain_target(window: MainWindow, large_project: Any, lc: ModuleType, near: int) -> tuple[str, int, int]:
    """The nearest quotation (by list row) to row ``near`` that is short, on one line and not overlapped: the
    stored id with its code-point range. Small enough to fit inside the viewport."""
    plan = lc.main_corpus().quotations
    kind_by_id = {large_project.main.quotation_ids[q.index]: q.kind for q in plan}
    text = lc.main_corpus().text
    total = window.document_quotations.count()
    for distance in range(total):
        for row in (near + distance, near - distance):
            if 0 <= row < total:
                identifier = str(window.document_quotations.item(row).data(ID_ROLE))
                view = window._quotations[identifier]
                snippet = text[view.start : view.end]
                if kind_by_id[identifier] == "plain" and "\n" not in snippet and "\u2029" not in snippet:
                    return identifier, view.start, view.end
    raise AssertionError("no plain quotation found")


# --- 1, 2, 8: what is displayed, and the 5,000 highlight ranges ------------------------------------


def test_the_displayed_document_is_exactly_the_stored_revision(
    shared: MainWindow, qapp: QApplication, large_project: Any, lc: ModuleType
) -> None:
    corpus = lc.main_corpus()
    binding = show_document(shared, qapp, large_project.main.document_id)
    document = shared.text_view.document()
    assert binding.faithful and binding.problem is None
    assert binding.text_sha256 == corpus.sha256 == lc.PINNED["main"]["sha256"]
    assert binding.revision_id == large_project.main.revision_id
    assert document.toRawText() == expected_raw_text(corpus.text)  # every character, in order
    assert document.characterCount() - 1 == corpus.utf16_length  # independent UTF-16 length (the encoder)
    assert document.blockCount() == corpus.text.count("\n") + corpus.text.count("\u2029") + 1
    assert shared.text_view.isReadOnly() and not document.isModified() and not document.isUndoAvailable()
    assert shared.document_quotations.count() == 5_000


def test_all_5000_highlight_ranges_are_the_stored_positions(
    shared: MainWindow, qapp: QApplication, large_project: Any, lc: ModuleType
) -> None:
    """Verifies the 5,000 ExtraSelection *ranges*; it does not claim that 5,000 highlights were painted on screen."""
    corpus = lc.main_corpus()
    show_document(shared, qapp, large_project.main.document_id)
    shared.document_quotations.setCurrentRow(-1)
    qapp.processEvents()
    expected = u16_pairs(lc, corpus.text, [(q.start, q.end) for q in corpus.quotations])
    shown = drawn(shared)
    assert len(shown) == 5_000
    assert Counter((s, e) for s, e, _emphasis in shown) == expected  # identical and nested ranges counted separately
    assert not any(emphasis for *_pair, emphasis in shown)  # nothing selected: nothing emphasized
    row = 1_234
    shared.document_quotations.setCurrentRow(row)
    view = shared._quotations[str(shared.document_quotations.item(row).data(ID_ROLE))]
    oracle = lc.utf16_positions(corpus.text, {view.start, view.end})
    after = drawn(shared)
    assert len(after) == 5_000 and after[-1] == (oracle[view.start], oracle[view.end], True)  # selected: last, strong
    assert sum(emphasis for *_pair, emphasis in after) == 1


def test_the_document_quotation_list_shows_every_quotation_with_its_codes(
    shared: MainWindow, qapp: QApplication, large_project: Any, lc: ModuleType
) -> None:
    corpus = lc.main_corpus()
    show_document(shared, qapp, large_project.main.document_id)
    widget = shared.document_quotations
    ids = [str(widget.item(r).data(ID_ROLE)) for r in range(widget.count())]
    assert len(ids) == len(set(ids)) == 5_000
    stored = [shared._quotations[i] for i in ids]
    assert [(v.start, v.end, v.quotation_id) for v in stored] == sorted(
        (v.start, v.end, v.quotation_id) for v in stored
    )
    uncoded = sum(1 for r in range(widget.count()) if widget.item(r).text().endswith(messages.NO_CODES))
    assert uncoded == sum(1 for q in corpus.quotations if not q.codes)


# --- 9, 10: navigation near the beginning, #2,500, #4,000 and the end; repeated jumps --------------


def test_navigation_reaches_early_middle_late_and_last_quotations_consistently_after_repeated_jumps(
    shared: MainWindow, qapp: QApplication, large_project: Any, lc: ModuleType
) -> None:
    corpus = lc.main_corpus()
    show_document(shared, qapp, large_project.main.document_id)
    view, bar = shared.text_view, shared.text_view.verticalScrollBar()
    rows = {"first": 0, "#2500": 2_499, "#4000": 3_999, "last": 4_999}
    targets = {name: plain_target(shared, large_project, lc, row) for name, row in rows.items()}
    oracle = lc.utf16_positions(corpus.text, {p for _i, s, e in targets.values() for p in (s, e)})
    geometry: dict[tuple[str, str], set[tuple[int, int]]] = {}
    maxima: list[int] = []
    order = ["last", "first", "#2500", "#4000", "last", "#2500", "first", "#4000", "first", "last", "#4000", "#2500"]
    for name in order * 2:  # end -> start, middle -> end and back, repeatedly
        identifier, start, end = targets[name]
        before = view.firstVisibleBlock().blockNumber()
        select_row(shared.document_quotations, identifier)
        qapp.processEvents()
        cursor = view.textCursor()
        assert cursor.position() == oracle[start] and not cursor.hasSelection()
        assert drawn(shared)[-1] == (oracle[start], oracle[end], True)
        end_cursor = QTextCursor(view.document())
        end_cursor.setPosition(oracle[end])
        viewport = view.viewport().rect()
        assert viewport.contains(view.cursorRect()) and viewport.contains(view.cursorRect(end_cursor)), name
        direction = "down" if cursor.blockNumber() > before else "up"  # ensureCursorVisible: bottom edge / top edge
        geometry.setdefault((name, direction), set()).add(
            (view.firstVisibleBlock().blockNumber(), view.cursorRect().top())
        )
        maxima.append(bar.maximum())
    # The visible result is a function of (target, approach direction), however many times the jump is repeated.
    assert all(len(seen) == 1 for seen in geometry.values()), geometry
    first_blocks = {name: next(iter(geometry[(name, d)]))[0] for name, d in geometry if d == "down" or name == "first"}
    assert first_blocks["first"] < first_blocks["#2500"] < first_blocks["#4000"] < first_blocks["last"]
    # Lazy layout: Qt refines its line count as it lays out text, so the scroll-bar range only ever grows. The raw bar
    # value of one target can differ between visits; the evidence report quantifies that (it is not asserted).
    assert maxima == sorted(maxima), maxima


def test_a_selected_quotation_is_painted_with_the_emphasis_colour(
    shared: MainWindow, qapp: QApplication, large_project: Any, lc: ModuleType
) -> None:
    """Genuinely painted pixel checks (offscreen): inside the selected quotation the background is the emphasis
    colour, just outside it is not. Quotations are tried (from row 3,000 on) until three fit on one line."""
    corpus = lc.main_corpus()
    show_document(shared, qapp, large_project.main.document_id)
    view = shared.text_view
    kind_by_id = {large_project.main.quotation_ids[q.index]: q.kind for q in corpus.quotations}
    checked = 0
    for row in range(3_000, 3_400):
        identifier = str(shared.document_quotations.item(row).data(ID_ROLE))
        stored = shared._quotations[identifier]
        if kind_by_id[identifier] != "plain" or "\n" in stored.text_snapshot or stored.end - stored.start > 30:
            continue
        select_row(shared.document_quotations, identifier)
        qapp.processEvents()
        oracle = lc.utf16_positions(corpus.text, {stored.start, stored.end})
        at_start, at_end = QTextCursor(view.document()), QTextCursor(view.document())
        at_start.setPosition(oracle[stored.start])
        at_end.setPosition(oracle[stored.end])
        first, last = view.cursorRect(at_start), view.cursorRect(at_end)
        if first.top() != last.top():
            continue  # wrapped across two lines: try the next one
        image = view.viewport().grab().toImage()
        # The grabbed image is in device pixels (a scaled display makes it larger than the viewport's logical size), so
        # every logical rectangle is mapped by the image's own ratio. Rounding moves a boundary by half a pixel at most.
        ratio = image.devicePixelRatio()

        def px(logical: float, scale: float = ratio) -> int:
            return round(logical * scale)

        top = px(first.top())
        height = min(px(first.height()), image.height() - top)
        inside_share, inside_count = emphasis_share(image, px(first.left() + 1), px(last.left()), top, height)

        # What the emphasis colour really is on this platform: the opaque pastel selected highlight over the viewport's
        # own background (the style paints it; the palette does not say it). The background is read where no quotation
        # can reach, the last pixel column of the image. Glyph edges are not the emphasis colour: native text is drawn
        # with ClearType, so the pixel helpers skip glyph antialias pixels darker than the background and allow a small
        # per-channel tolerance for rounding and ClearType fringes (A9.3c3.4 evidence).
        edge = Counter(QColor(image.pixel(image.width() - 1, y)).rgb() for y in range(image.height()))
        background = QColor(edge.most_common(1)[0][0])
        channels = (background.red(), background.green(), background.blue())
        assert min(channels) >= 230 and max(channels) - min(channels) <= 4, channels  # a plain light background
        alpha = HIGHLIGHT_SELECTED.alpha()

        def blended(source: int, behind: int, opacity: int = alpha) -> int:
            return (source * opacity + behind * (255 - opacity) + 127) // 255

        expected = (
            blended(HIGHLIGHT_SELECTED.red(), background.red()),
            blended(HIGHLIGHT_SELECTED.green(), background.green()),
            blended(HIGHLIGHT_SELECTED.blue(), background.blue()),
        )

        def solid_emphasis(
            x0: int, x1: int, image: QImage = image, top: int = top, height: int = height, expected: Any = expected
        ) -> tuple[int, int]:
            """(pixels equal to the expected emphasis colour, pixels that are not glyph) in the box; the colour match
            allows a small per-channel tolerance for rounding and ClearType fringes and nothing else."""
            exact = other = 0
            minimum_sum = 0.8 * sum(expected)
            for x in range(max(x0, 0), min(x1, image.width())):
                for y in range(top, top + height):
                    c = QColor(image.pixel(x, y))
                    if c.red() + c.green() + c.blue() < minimum_sum:
                        continue  # a glyph pixel
                    if all(
                        abs(have - want) <= 7
                        for have, want in zip((c.red(), c.green(), c.blue()), expected, strict=True)
                    ):
                        exact += 1
                    else:
                        other += 1
            return exact, exact + other

        inside_exact, inside_total = solid_emphasis(px(first.left() + 1), px(last.left()))
        beyond_end, _ = solid_emphasis(px(last.left() + 1), px(last.left() + 25))
        before_start, _ = solid_emphasis(px(first.left() - 25), px(first.left()) - 1)
        assert inside_share >= 0.8 and inside_count > 0, (
            inside_share,
            inside_count,
        )  # painted with the emphasis colour
        assert inside_exact / max(1, inside_total) >= 0.8, (inside_exact, inside_total, expected)  # and exactly it
        assert beyond_end == 0, (beyond_end, expected)  # not beyond the quotation's end
        assert before_start == 0, (before_start, expected)  # and not before its start
        checked += 1
        if checked == 3:
            break
    assert checked == 3, "no single-line plain quotation found to check"


# --- 11: the huge single paragraph -----------------------------------------------------------------


def test_a_huge_single_paragraph_is_displayed_and_navigated_faithfully(
    shared: MainWindow, qapp: QApplication, large_project: Any, lc: ModuleType
) -> None:
    corpus = lc.paragraph_corpus()
    binding = show_document(shared, qapp, large_project.paragraph.document_id)
    document = shared.text_view.document()
    assert binding.faithful and binding.text_sha256 == corpus.sha256 == lc.PINNED["paragraph"]["sha256"]
    assert document.blockCount() == 1 and document.characterCount() - 1 == corpus.utf16_length
    assert document.toRawText() == corpus.text
    expected = u16_pairs(lc, corpus.text, [(q.start, q.end) for q in corpus.quotations])
    shown = drawn(shared)
    assert len(shown) == 400 and Counter((s, e) for s, e, _e in shown) == expected
    kind_by_id = {large_project.paragraph.quotation_ids[q.index]: q.kind for q in corpus.quotations}
    rows = {"first": 0, "middle": 200, "last": 399}
    view = shared.text_view
    geometry: dict[tuple[str, str], set[int]] = {}
    chosen: dict[str, tuple[str, int, int]] = {}
    for name, row in rows.items():
        for distance in range(400):
            for candidate in (row + distance, row - distance):
                if 0 <= candidate < 400 and name not in chosen:
                    identifier = str(shared.document_quotations.item(candidate).data(ID_ROLE))
                    stored = shared._quotations[identifier]
                    if kind_by_id[identifier] == "plain" and stored.end - stored.start <= 40:
                        chosen[name] = (identifier, stored.start, stored.end)
            if name in chosen:
                break
    oracle = lc.utf16_positions(corpus.text, {p for _i, s, e in chosen.values() for p in (s, e)})
    previous = 0
    for name in ["last", "first", "middle", "last", "middle", "first", "last", "middle"]:
        identifier, start, end = chosen[name]
        select_row(shared.document_quotations, identifier)
        qapp.processEvents()
        assert view.textCursor().position() == oracle[start]
        end_cursor = QTextCursor(view.document())
        end_cursor.setPosition(oracle[end])
        assert view.viewport().rect().contains(view.cursorRect()), name
        assert view.viewport().rect().contains(view.cursorRect(end_cursor)), name
        direction = "down" if oracle[start] > previous else "up"
        geometry.setdefault((name, direction), set()).add(view.cursorRect().top())
        previous = oracle[start]
    # One block only: the visible row of a target depends on the approach direction, not on how often it is visited.
    assert all(len(rows_seen) == 1 for rows_seen in geometry.values()), geometry


# --- 12: cross-document navigation from coded results ----------------------------------------------


def test_coded_results_navigate_between_the_short_and_the_large_documents(
    shared: MainWindow, qapp: QApplication, large_project: Any, lc: ModuleType
) -> None:
    """The right document, the right stored range and the right highlight (visibility is the next test)."""
    corpus = lc.main_corpus()
    show_document(shared, qapp, large_project.small.document_id)
    jornada = large_project.code_ids["Jornada"]
    assert shared.codes.select_code(jornada)
    pump(qapp, lambda: shared.idle and shared.coded_quotations.count() > 100)
    small_plan = lc.small_quotations()
    small_id = large_project.small.quotation_ids[0]  # "Salgo temprano" is coded Jornada
    assert "Jornada" in small_plan[0][2]
    main_plan = [q for q in corpus.quotations if "Jornada" in q.codes]
    late = main_plan[len(main_plan) * 3 // 4]
    late_id = large_project.main.quotation_ids[late.index]
    listed = {str(shared.coded_quotations.item(r).data(ID_ROLE)) for r in range(shared.coded_quotations.count())}
    assert {small_id, late_id} <= listed

    small_document = large_project.small.document_id
    select_row(shared.coded_quotations, small_id)
    shared.go_to_coded_quotation()
    pump(qapp, lambda: shared.idle and shared._binding is not None and shared._binding.document_id == small_document)
    start, end = small_plan[0][0], small_plan[0][1]
    oracle = lc.utf16_positions(lc.SMALL_DOCUMENT, {start, end})
    assert shared.text_view.document().toRawText() == expected_raw_text(lc.SMALL_DOCUMENT)
    assert shared.text_view.textCursor().position() == oracle[start]
    assert drawn(shared)[-1] == (oracle[start], oracle[end], True)

    main_document = large_project.main.document_id
    select_row(shared.coded_quotations, late_id)
    shared.go_to_coded_quotation()
    pump(qapp, lambda: shared.idle and shared._binding is not None and shared._binding.document_id == main_document)
    oracle = lc.utf16_positions(corpus.text, {late.start, late.end})
    assert shared.text_view.textCursor().position() == oracle[late.start]
    assert drawn(shared)[-1] == (oracle[late.start], oracle[late.end], True)


@pytest.mark.parametrize("fraction", [0.05, 0.25, 0.5, 0.75, 0.95, 0.999])
def test_the_target_of_a_cross_document_navigation_is_inside_the_viewport(
    shared: MainWindow, qapp: QApplication, large_project: Any, lc: ModuleType, fraction: float
) -> None:
    """Minimal reproduction for the Stage 6a navigation finding: from the short document, activate a coded result that
    lies ``fraction`` of the way through the large document. Every other check passes; for the later positions the
    first navigation after the document switch leaves the quotation outside the viewport (the view stops near the end
    of the pre-layout scroll range). Strict on purpose: it is not skipped and not expected to fail."""
    corpus = lc.main_corpus()
    target_cp = int(corpus.cp_length * fraction)
    candidates = [q for q in corpus.quotations if q.kind == "plain" and len(q.codes) == 1 and q.end - q.start <= 30]
    planned = min(candidates, key=lambda q: abs(q.start - target_cp))
    identifier = large_project.main.quotation_ids[planned.index]
    show_document(shared, qapp, large_project.small.document_id)
    assert shared.codes.select_code(large_project.code_ids[planned.codes[0]])

    def listed() -> bool:
        rows = (str(shared.coded_quotations.item(r).data(ID_ROLE)) for r in range(shared.coded_quotations.count()))
        return shared.idle and identifier in set(rows)

    pump(qapp, listed)
    select_row(shared.coded_quotations, identifier)
    main_document = large_project.main.document_id
    shared.go_to_coded_quotation()
    pump(qapp, lambda: shared.idle and shared._binding is not None and shared._binding.document_id == main_document)
    view = shared.text_view
    oracle = lc.utf16_positions(corpus.text, {planned.start, planned.end})
    assert view.textCursor().position() == oracle[planned.start]  # the stored range is selected ...
    end_cursor = QTextCursor(view.document())
    end_cursor.setPosition(oracle[planned.end])
    viewport = view.viewport().rect()
    first, last = view.cursorRect(), view.cursorRect(end_cursor)
    assert viewport.contains(first) and viewport.contains(last), (  # ... and shown
        f"target at {fraction:.3f} of the document is outside the viewport: cursor rect top {first.top()}, "
        f"viewport height {viewport.height()}, first visible block {view.firstVisibleBlock().blockNumber()}, "
        f"target block {view.textCursor().blockNumber()}"
    )


# --- 3-7: exact selections through the bridge and through the window -------------------------------


def revision_text(large_project: Any, lc: ModuleType) -> RevisionText:
    corpus = lc.main_corpus()
    facts = large_project.main
    return RevisionText(
        facts.document_id,
        facts.revision_id,
        1,
        corpus.text,
        corpus.sha256,
        corpus.cp_length,
        corpus.sha256,
        False,
        "LF",
        False,
    )


def test_the_bridge_converts_real_selections_exactly_on_the_large_document(
    qapp: QApplication, large_project: Any, lc: ModuleType
) -> None:
    corpus = lc.main_corpus()
    view = QPlainTextEdit()
    binding = DisplayedDocument.show(view, revision_text(large_project, lc))
    assert binding.faithful and view.document().characterCount() - 1 == corpus.utf16_length
    late_astral = corpus.astral_positions[2_500]  # more than two thousand astral characters precede it
    special = [q for q in corpus.quotations if q.kind in {"split_start", "split_end", "astral_start", "astral_end"}]
    ranges = [
        (10, 30),
        (corpus.cp_length // 2 - 17, corpus.cp_length // 2 + 16),
        (corpus.cp_length - 60, corpus.cp_length - 1),
        (late_astral - 3, late_astral + 5),
        (late_astral, late_astral + 1),
        *[(q.start, q.end) for q in special[::7]],
    ]
    oracle = lc.utf16_positions(corpus.text, {p for r in ranges for p in r})
    for start, end in ranges:
        cursor = view.textCursor()
        cursor.setPosition(oracle[start])
        cursor.setPosition(oracle[end], QTextCursor.MoveMode.KeepAnchor)
        view.setTextCursor(cursor)
        anchor = binding.selection(view)
        assert isinstance(anchor, CpRange) and (int(anchor.start), int(anchor.end)) == (start, end)
        assert anchor.revision_id == binding.revision_id and anchor.text_sha256 == corpus.sha256
    backwards = view.textCursor()
    backwards.setPosition(oracle[ranges[1][1]])
    backwards.setPosition(oracle[ranges[1][0]], QTextCursor.MoveMode.KeepAnchor)
    view.setTextCursor(backwards)
    assert (int(binding.selection(view).start), int(binding.selection(view).end)) == ranges[1]
    empty = view.textCursor()
    empty.setPosition(oracle[10])
    view.setTextCursor(empty)
    with pytest.raises(SelectionRefused) as refused:
        binding.selection(view)
    assert refused.value.reason == "empty_selection"


def test_a_position_between_the_two_halves_of_an_astral_character_is_refused_anywhere_in_the_large_document(
    qapp: QApplication, large_project: Any, lc: ModuleType
) -> None:
    corpus = lc.main_corpus()
    view = QPlainTextEdit()
    binding = DisplayedDocument.show(view, revision_text(large_project, lc))
    astral = corpus.astral_positions
    probes = [astral[0], astral[len(astral) // 2], astral[-1]]
    oracle = lc.utf16_positions(corpus.text, set(probes))
    for astral_cp in probes:
        interior = oracle[astral_cp] + 1

        class Cursor:
            def selectionStart(self, interior: int = interior) -> int:
                return interior - 5

            def selectionEnd(self, interior: int = interior) -> int:
                return interior

        view.textCursor = Cursor  # type: ignore[assignment,method-assign]
        with pytest.raises(SelectionRefused) as refused:
            binding.selection(view)
        assert refused.value.reason == "SurrogateInteriorError"


def test_creating_quotations_through_the_window_stores_exact_ranges_and_flags_split_clusters(
    qapp: QApplication, prompts: Any, project_copy: Path, large_project: Any, lc: ModuleType
) -> None:
    corpus = lc.main_corpus()
    window = MainWindow(prompts=prompts)
    window.resize(1100, 520)
    window.show()
    try:
        open_in(window, prompts, qapp, project_copy)
        show_document(window, qapp, large_project.main.document_id)
        assert window.document_quotations.count() == 5_000
        late_astral = corpus.astral_positions[2_500]
        split = next(q for q in corpus.quotations if q.kind == "split_end" and q.start > corpus.cp_length // 3)
        cases = [
            ("start", 7, 29, False),
            ("middle", corpus.cp_length // 2 - 17, corpus.cp_length // 2 + 16, None),
            ("end", corpus.cp_length - 60, corpus.cp_length - 1, False),
            ("after thousands of astral characters", late_astral - 3, late_astral + 5, False),
            ("split cluster", split.start, split.end, True),
        ]
        oracle = lc.utf16_positions(corpus.text, {p for _n, s, e, _f in cases for p in (s, e)})
        for name, start, end, flagged in cases:
            before = set(window._quotations)
            cursor = window.text_view.textCursor()
            cursor.setPosition(oracle[start])
            cursor.setPosition(oracle[end], QTextCursor.MoveMode.KeepAnchor)
            window.text_view.setTextCursor(cursor)
            window.action_quote.trigger()
            pump(qapp, lambda: window.idle)
            (new,) = set(window._quotations) - before
            stored = window._quotations[new]
            assert (stored.start, stored.end) == (start, end), name
            assert stored.text_snapshot == corpus.text[start:end], name
            if flagged is not None:
                assert (window.banner_kind == "warning") == flagged, (name, window.banner.text())
        assert window.document_quotations.count() == 5_005
        zero = window.text_view.textCursor()
        zero.setPosition(oracle[7])
        window.text_view.setTextCursor(zero)
        window.create_quotation()
        assert window.banner.text() == messages.SELECTION["empty_selection"]
        assert window.document_quotations.count() == 5_005
    finally:
        window.close()
        assert window.worker.isFinished()
    assert lock_is_free(project_copy)


# --- 13-15: reopening, shutdown during a large load, nothing left behind ---------------------------


def test_closing_and_reopening_the_project_restores_the_same_document(
    qapp: QApplication, prompts: Any, project_copy: Path, large_project: Any, lc: ModuleType
) -> None:
    corpus = lc.main_corpus()
    window = MainWindow(prompts=prompts)
    try:
        open_in(window, prompts, qapp, project_copy)
        first = show_document(window, qapp, large_project.main.document_id)
        window.action_close.trigger()
        pump(qapp, lambda: window.idle)
        assert window.documents.count() == 0 and window.text_view.toPlainText() == "" and lock_is_free(project_copy)
        open_in(window, prompts, qapp, project_copy)
        second = show_document(window, qapp, large_project.main.document_id)
        assert second is not first and second.faithful and second.text_sha256 == first.text_sha256 == corpus.sha256
        assert window.document_quotations.count() == 5_000
    finally:
        window.close()
        assert window.worker.isFinished()


def test_closing_the_window_during_a_large_load_ends_the_worker_and_releases_the_lock(
    qapp: QApplication, prompts: Any, project_copy: Path, large_project: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = MainWindow(prompts=prompts)
    open_in(window, prompts, qapp, project_copy)
    entered, release = threading.Event(), threading.Event()
    seen: dict[str, Any] = {}
    real = queries.current_revision_text

    def held(session: Any, document_id: Any) -> Any:
        seen["thread"] = threading.get_ident()
        entered.set()
        assert release.wait(120)
        return real(session, document_id)

    monkeypatch.setattr(worker_module, "current_revision_text", held)
    window.documents.setCurrentRow(0)  # a LoadDocument of the large document starts on the worker thread
    pump(qapp, entered.is_set)
    assert seen["thread"] != threading.get_ident()  # the read runs on the session-owning worker, not the GUI thread
    beats: list[float] = []
    timer = QTimer()
    timer.setInterval(10)
    timer.timeout.connect(lambda: beats.append(time.monotonic()))
    timer.start()
    deadline = time.monotonic() + 0.4
    while time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.002)
    timer.stop()
    assert len(beats) >= 10  # the GUI thread kept running while the worker held the load
    QTimer.singleShot(100, release.set)  # released from inside closeEvent, while the window waits for the worker
    window.close()
    assert window.worker.isFinished() and lock_is_free(project_copy)
    log = [state for _rid, kind, state in window.request_log if kind == "LoadDocument"]
    assert log[-1] == "discarded" and "completed" in log  # the load finished on the worker; its reply was not applied
    suffixes = ("-journal", "-wal", "-shm", ".partial", ".recovery-pending")
    assert [p.name for p in project_copy.parent.rglob("*") if p.name.endswith(suffixes)] == []
    result = ProjectSession.open(project_copy)  # the project is intact and opens again
    assert isinstance(result, SessionOpened)
    try:
        assert len(queries.quotations_by_document(result.session, large_project.main.document_id)) == 5_000
    finally:
        result.session.close()


# --- Stage 6a corrective increment: visibility, latest-wins and shutdown around cross-document navigation ----------
# The cross-document visibility cases above stay as they were; these add painted emphasis, a second window size,
# other starting documents, latest-wins, a pending load that is overtaken, and shutdown. All use the stored ids and
# ranges only, with the encoder-based UTF-16 oracle. Native Windows: start a fresh process with
# ASPICIOQDA_UI_TEST_PLATFORM=windows (tests/ui/conftest.py); the default stays offscreen.


def candidates_near(lc: ModuleType, fraction: float, *, count: int = 8, code: str | None = None) -> list[Any]:
    """Short plain single-code quotations of the main corpus, nearest first to ``fraction`` of the document."""
    corpus = lc.main_corpus()
    target_cp = int(corpus.cp_length * fraction)
    pool = [
        q
        for q in corpus.quotations
        if q.kind == "plain" and len(q.codes) == 1 and q.end - q.start <= 24 and (code is None or q.codes[0] == code)
    ]
    return sorted(pool, key=lambda q: abs(q.start - target_cp))[:count]


def row_ids(widget: QListWidget) -> set[str]:
    return {str(widget.item(r).data(ID_ROLE)) for r in range(widget.count())}


def coded_list_has(window: MainWindow, *identifiers: str) -> Callable[[], bool]:
    return lambda: window.idle and set(identifiers) <= row_ids(window.coded_quotations)


def go_from(window: MainWindow, app: QApplication, large_project: Any, from_document: str, planned: Any) -> str:
    """Show ``from_document``, select the planned quotation's code and activate its coded result; wait until the main
    document is displayed and every request has settled. Checks that the viewport width never changed on the way."""
    show_document(window, app, from_document)
    view = window.text_view
    assert view.verticalScrollBar().isVisible()  # the scroll bar is there while the other document is shown
    width = view.viewport().width()
    identifier = str(large_project.main.quotation_ids[planned.index])
    assert window.codes.select_code(large_project.code_ids[planned.codes[0]])
    pump(app, coded_list_has(window, identifier))
    select_row(window.coded_quotations, identifier)
    window.go_to_coded_quotation()
    main_document = large_project.main.document_id
    pump(app, lambda: window.idle and window._binding is not None and window._binding.document_id == main_document)
    assert view.viewport().width() == width  # no re-wrap from a bar appearing: this is the mechanism of the defect
    return identifier


def check_target_shown(window: MainWindow, lc: ModuleType, planned: Any, identifier: str) -> tuple[QRect, QRect]:
    """Exact stored range, exact UTF-16 position, one emphasized highlight, and the target inside the viewport."""
    corpus = lc.main_corpus()
    stored = window._quotations[identifier]
    assert (stored.start, stored.end) == (planned.start, planned.end)  # the stored range is what the plan says
    assert stored.text_snapshot == corpus.text[planned.start : planned.end]
    oracle = lc.utf16_positions(corpus.text, {planned.start, planned.end})
    astral_before = bisect.bisect_left(corpus.astral_positions, planned.start)
    assert oracle[planned.start] == planned.start + astral_before  # each astral character adds one UTF-16 unit
    view = window.text_view
    cursor = view.textCursor()
    assert cursor.position() == oracle[planned.start] and not cursor.hasSelection()
    marks = drawn(window)
    assert marks[-1] == (oracle[planned.start], oracle[planned.end], True) and sum(m[2] for m in marks) == 1
    end_cursor = QTextCursor(view.document())
    end_cursor.setPosition(oracle[planned.end])
    viewport = view.viewport().rect()
    first, last = view.cursorRect(), view.cursorRect(end_cursor)
    assert viewport.contains(first) and viewport.contains(last), (
        f"cursor rect top {first.top()}, viewport {viewport.width()}x{viewport.height()}, "
        f"first visible block {view.firstVisibleBlock().blockNumber()}, target block {cursor.blockNumber()}"
    )
    return first, last


def painted_emphasis(view: QPlainTextEdit, first: QRect, last: QRect) -> tuple[float, int, int]:
    """(share of emphasis pixels inside the quotation, their count, solid emphasis pixels beyond its end), in logical
    coordinates (the grabbed image is scaled by its device pixel ratio on a scaled display)."""
    image = view.viewport().grab().toImage()
    ratio = image.devicePixelRatio()

    def box(x0: int, x1: int) -> tuple[float, int]:
        top, height = round(first.top() * ratio), round(first.height() * ratio)
        return emphasis_share(image, round(x0 * ratio), min(round(x1 * ratio), image.width()), top, height)

    def emphasis_at(x: int, y: int) -> bool:
        c = QColor(image.pixel(x, y))
        expected = (HIGHLIGHT_SELECTED.red(), HIGHLIGHT_SELECTED.green(), HIGHLIGHT_SELECTED.blue())
        return all(abs(have - want) <= 7 for have, want in zip((c.red(), c.green(), c.blue()), expected, strict=True))

    def solid_beyond_end() -> int:
        # Emphasis-coloured pixels with an emphasis-coloured pixel on both sides: the highlight itself. Isolated
        # single pixels are ClearType colour fringes of the glyphs (native Windows text), not highlight.
        x0, x1 = round((last.left() + 2) * ratio), min(round((last.left() + 25) * ratio), image.width() - 1)
        top, height = round(first.top() * ratio), round(first.height() * ratio)
        return sum(
            1
            for x in range(x0 + 1, x1)
            for y in range(top, top + height)
            if emphasis_at(x - 1, y) and emphasis_at(x, y) and emphasis_at(x + 1, y)
        )

    share, count = box(first.left() + 2, last.left() - 1)
    return share, count, solid_beyond_end()


def navigate_and_check_painted(
    window: MainWindow, app: QApplication, large_project: Any, lc: ModuleType, from_document: str, fraction: float
) -> None:
    """Cross-document navigation to a quotation near ``fraction``; the first candidate that fits on one line must also
    be painted with the emphasis colour (the others are still checked for position and visibility)."""
    for planned in candidates_near(lc, fraction):
        identifier = go_from(window, app, large_project, from_document, planned)
        first, last = check_target_shown(window, lc, planned, identifier)
        if first.top() != last.top():
            continue  # wrapped over two lines: try the next candidate
        share, count, outside = painted_emphasis(window.text_view, first, last)
        assert share >= 0.8 and count > 0, (share, count)  # painted with the emphasis colour ...
        assert outside == 0, outside  # ... and not beyond the quotation's end
        return
    raise AssertionError("no single-line quotation among the candidates")


# A. cross-document navigation, painted emphasis (offscreen or native)


@pytest.mark.parametrize("fraction", [0.75, 0.999])
def test_a_late_target_is_visible_exact_and_painted_after_a_cross_document_navigation(
    shared: MainWindow, qapp: QApplication, large_project: Any, lc: ModuleType, fraction: float
) -> None:
    navigate_and_check_painted(shared, qapp, large_project, lc, large_project.small.document_id, fraction)


# D. from the huge single paragraph


@pytest.mark.parametrize("fraction", [0.75, 0.95])
def test_navigation_from_the_huge_single_paragraph_document_to_a_late_quotation_is_visible(
    shared: MainWindow, qapp: QApplication, large_project: Any, lc: ModuleType, fraction: float
) -> None:
    navigate_and_check_painted(shared, qapp, large_project, lc, large_project.paragraph.document_id, fraction)


# E. a second window geometry


@pytest.mark.parametrize("fraction", [0.75, 0.999])
def test_a_target_is_visible_in_a_larger_window_and_the_viewport_width_is_stable(
    shared: MainWindow, qapp: QApplication, large_project: Any, lc: ModuleType, fraction: float
) -> None:
    original = shared.size()
    shared.resize(1400, 800)
    try:
        qapp.processEvents()
        navigate_and_check_painted(shared, qapp, large_project, lc, large_project.small.document_id, fraction)
        assert shared.text_view.viewport().height() > 425  # the larger geometry is really in use
    finally:
        shared.resize(original)
        qapp.processEvents()


# B. latest wins


def test_a_late_target_followed_at_once_by_an_early_one_shows_only_the_latest(
    shared: MainWindow, qapp: QApplication, large_project: Any, lc: ModuleType
) -> None:
    late = candidates_near(lc, 0.95)[0]
    code = late.codes[0]
    early = candidates_near(lc, 0.25, code=code)[0]
    late_id = str(large_project.main.quotation_ids[late.index])
    early_id = str(large_project.main.quotation_ids[early.index])
    show_document(shared, qapp, large_project.small.document_id)
    assert shared.codes.select_code(large_project.code_ids[code])
    pump(qapp, coded_list_has(shared, late_id, early_id))
    before = {i for i, kind, _s in shared.request_log if kind == "LoadDocument"}
    select_row(shared.coded_quotations, late_id)
    shared.go_to_coded_quotation()
    select_row(shared.coded_quotations, early_id)  # before any reply can be applied
    shared.go_to_coded_quotation()
    main_document = large_project.main.document_id
    pump(qapp, lambda: shared.idle and shared._binding is not None and shared._binding.document_id == main_document)
    check_target_shown(shared, lc, early, early_id)  # the latest request is on screen, exact and visible
    assert shared.document_quotations.currentItem().data(ID_ROLE) == early_id
    new = sorted({i for i, kind, _s in shared.request_log if kind == "LoadDocument"} - before)
    assert len(new) == 1  # one load served both activations: the late one was never navigated to
    assert [s for i, _k, s in shared.request_log if i == new[0]] == ["queued", "running", "completed"]


# C, G. an overtaken or interrupted load


class HeldLoad:
    """Holds the worker's load of one document until released (the worker thread is never terminated)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, document_id: str) -> None:
        self.entered, self.release = threading.Event(), threading.Event()
        real = queries.current_revision_text

        def held(session: Any, requested: Any) -> Any:
            if requested == document_id and not self.release.is_set():
                self.entered.set()
                assert self.release.wait(120)
            return real(session, requested)

        monkeypatch.setattr(worker_module, "current_revision_text", held)


def pending_target(window: MainWindow) -> object:
    return window._target


def load_states(window: MainWindow, since: set[int]) -> list[list[str]]:
    ids = sorted({i for i, kind, _s in window.request_log if kind == "LoadDocument"} - since)
    return [[s for i, _k, s in window.request_log if i == request_id] for request_id in ids]


def test_switching_documents_while_a_late_navigation_is_loading_applies_nothing_stale(
    shared: MainWindow, qapp: QApplication, large_project: Any, lc: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    planned = candidates_near(lc, 0.95)[0]
    identifier = str(large_project.main.quotation_ids[planned.index])
    show_document(shared, qapp, large_project.small.document_id)
    assert shared.codes.select_code(large_project.code_ids[planned.codes[0]])
    pump(qapp, coded_list_has(shared, identifier))
    hold = HeldLoad(monkeypatch, large_project.main.document_id)
    since = {i for i, kind, _s in shared.request_log if kind == "LoadDocument"}
    try:
        select_row(shared.coded_quotations, identifier)
        shared.go_to_coded_quotation()
        pump(qapp, hold.entered.is_set)
        assert pending_target(shared) is not None
        paragraph_row = next(
            r
            for r in range(shared.documents.count())
            if shared.documents.item(r).data(ID_ROLE) == large_project.paragraph.document_id
        )
        shared.documents.setCurrentRow(paragraph_row)  # the user moves on while the large load is still running
        assert pending_target(shared) is None  # the earlier navigation request is abandoned
        hold.release.set()
        paragraph = large_project.paragraph.document_id
        pump(qapp, lambda: shared.idle and shared._binding is not None and shared._binding.document_id == paragraph)
    finally:
        hold.release.set()
    assert shared.text_view.document().characterCount() - 1 == lc.paragraph_corpus().utf16_length
    assert not any(emphasis for *_pair, emphasis in drawn(shared))  # nothing was navigated to
    assert shared.text_view.textCursor().position() == 0
    states = load_states(shared, since)
    assert states[0] == ["queued", "running", "completed", "discarded"] and states[-1][-1] == "completed", states


def test_closing_the_project_while_a_late_navigation_is_loading_applies_nothing_stale(
    qapp: QApplication,
    prompts: Any,
    project_copy: Path,
    large_project: Any,
    lc: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = MainWindow(prompts=prompts)
    window.resize(1100, 520)
    window.show()
    hold = HeldLoad(monkeypatch, large_project.main.document_id)
    try:
        open_in(window, prompts, qapp, project_copy)
        planned = candidates_near(lc, 0.95)[0]
        identifier = str(large_project.main.quotation_ids[planned.index])
        show_document(window, qapp, large_project.small.document_id)
        assert window.codes.select_code(large_project.code_ids[planned.codes[0]])
        pump(qapp, coded_list_has(window, identifier))
        select_row(window.coded_quotations, identifier)
        window.go_to_coded_quotation()
        pump(qapp, hold.entered.is_set)
        window.action_close.trigger()  # queued behind the held load on the worker
        hold.release.set()
        pump(qapp, lambda: window.idle and not window._project_open)
        assert pending_target(window) is None and window._binding is None
        assert window.documents.count() == 0 and window.text_view.toPlainText() == ""
        assert window.text_view.extraSelections() == [] and window.text_view.textCursor().position() == 0
        loads = [s for _i, kind, s in window.request_log if kind == "LoadDocument"]
        assert loads[-1] == "discarded"  # the large document's reply belonged to the closed project
        assert lock_is_free(project_copy)
    finally:
        hold.release.set()
        window.close()
        assert window.worker.isFinished()


def test_closing_the_window_while_a_late_navigation_is_loading_applies_nothing_and_releases_the_lock(
    qapp: QApplication,
    prompts: Any,
    project_copy: Path,
    large_project: Any,
    lc: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = MainWindow(prompts=prompts)
    window.resize(1100, 520)
    window.show()
    hold = HeldLoad(monkeypatch, large_project.main.document_id)
    try:
        open_in(window, prompts, qapp, project_copy)
        planned = candidates_near(lc, 0.95)[0]
        identifier = str(large_project.main.quotation_ids[planned.index])
        show_document(window, qapp, large_project.small.document_id)
        assert window.codes.select_code(large_project.code_ids[planned.codes[0]])
        pump(qapp, coded_list_has(window, identifier))
        select_row(window.coded_quotations, identifier)
        window.go_to_coded_quotation()
        pump(qapp, hold.entered.is_set)
        QTimer.singleShot(100, hold.release.set)  # released from inside closeEvent, while the window waits
        window.close()
    finally:
        hold.release.set()
    assert window.worker.isFinished() and lock_is_free(project_copy)
    loads = [s for _i, kind, s in window.request_log if kind == "LoadDocument"]
    assert loads[-1] == "discarded"  # the large document's reply was not applied
    assert window.text_view.toPlainText() == "" and window.text_view.extraSelections() == []
    assert window.text_view.textCursor().position() == 0
    suffixes = ("-journal", "-wal", "-shm", ".partial", ".recovery-pending")
    assert [p.name for p in project_copy.parent.rglob("*") if p.name.endswith(suffixes)] == []
