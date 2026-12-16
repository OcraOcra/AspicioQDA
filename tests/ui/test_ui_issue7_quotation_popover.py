"""Issue #7: quotation highlight tokens, click/drag/double-click transitions, floating codes popover and pastel colors.

Synthetic Unicode text only (includes an accented Spanish line); offscreen and native Windows compatible.
"""

from __future__ import annotations

import random
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPalette, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel
from tests.ui.conftest import FakePrompts

from aspicioqda.app import commands
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.ids import CodeId, DocumentId, QuotationId
from aspicioqda.ui import messages
from aspicioqda.ui.code_picker import ExistingCodePick
from aspicioqda.ui.main_window import (
    HIGHLIGHT,
    HIGHLIGHT_SELECTED,
    ID_ROLE,
    QUOTATION_COLOR_ROLE,
    MainWindow,
)
from aspicioqda.ui.quotation_highlights import (
    DARK_QUOTATION_TOKENS,
    LIGHT_QUOTATION_TOKENS,
    PASTEL_QUOTATION_COLORS,
    random_pastel_color,
    tokens_for_palette,
)

type Wait = Callable[[Callable[[], bool]], None]

TEXT = (
    "Tomemos nota de la primera l\u00ednea sin cita.\n"
    "Relleno uno para separar visualmente el texto.\n"
    "Relleno dos para separar visualmente el texto.\n"
    "Relleno tres para separar visualmente el texto.\n"
    "Relleno cuatro para separar visualmente el texto.\n"
    "Relleno cinco para separar visualmente el texto.\n"
    "Relleno seis para separar visualmente el texto.\n"
    "Relleno siete para separar visualmente el texto.\n"
    "Relleno ocho para separar visualmente el texto.\n"
    "Relleno nueve para separar visualmente el texto.\n"
    "Texto de la cita inferior para abrir el panel.\n"
    "Tomemos palabra final fuera de cualquier cita.\n"
)

TOP_START = TEXT.index("primera")
TOP_END = TEXT.index(" sin cita")
LOW_START = TEXT.index("cita inferior")
LOW_END = LOW_START + len("cita inferior")
OUTSIDE_POS = TEXT.index("Relleno dos") + 2


MULTILINE_TEXT = (
    "Linea fuera antes.\nCita multiparte primera linea\ny segunda linea de la cita.\nFinal fuera despues.\n"
)
MULTILINE_START = MULTILINE_TEXT.index("Cita multiparte")
MULTILINE_END = MULTILINE_TEXT.index(" de la cita")
ASTRAL_TEXT = "Inicio \U0001f600\U0001f600 texto de cita aqu\u00ed y final.\nOtra l\u00ednea sin cita.\n"
ASTRAL_START = ASTRAL_TEXT.index("texto de cita")
ASTRAL_END = ASTRAL_TEXT.index(" y final")


@dataclass(frozen=True)
class Built:
    path: Path
    document_id: DocumentId
    top_quotation_id: QuotationId
    low_quotation_id: QuotationId
    code_a: CodeId
    code_b: CodeId


@dataclass(frozen=True)
class SingleBuilt:
    path: Path
    document_id: DocumentId
    quotation_id: QuotationId


def settle(qapp: QApplication, rounds: int = 3) -> None:
    for _ in range(rounds):
        qapp.processEvents()


def u16(text: str, cp: int) -> int:
    return len(text[:cp].encode("utf-16-le")) // 2


def query(path: Path, sql: str, params: tuple[object, ...] = ()) -> list[tuple[object, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute(sql, params).fetchall())
    finally:
        conn.close()


def build(tmp_path: Path) -> Built:
    path = tmp_path / "issue7.aspicio"
    source = tmp_path / "doc.txt"
    source.write_text(TEXT, encoding="utf-8")
    created = ProjectSession.create(path, project_name="Issue 7", author_name="Investigadora")
    assert isinstance(created, SessionOpened)
    with created.session as session:
        document_id = commands.import_text_document(session, source).document_id
        top = commands.create_quotation(session, document_id, TOP_START, TOP_END).quotation_id
        low = commands.create_quotation(session, document_id, LOW_START, LOW_END).quotation_id
        code_a = commands.create_code(session, "Tema_A", color="#225588")
        code_b = commands.create_code(session, "Tema_B", color="#44aa66")
        commands.apply_code(session, low, code_a)
        commands.apply_code(session, low, code_b)
    return Built(path, document_id, top, low, code_a, code_b)


def build_single(tmp_path: Path, text: str, start: int, end: int, *, name: str) -> SingleBuilt:
    path = tmp_path / name
    source = tmp_path / f"{path.stem}.txt"
    source.write_text(text, encoding="utf-8")
    created = ProjectSession.create(path, project_name="Issue 7 single", author_name="Investigadora")
    assert isinstance(created, SessionOpened)
    with created.session as session:
        document_id = commands.import_text_document(session, source).document_id
        quotation_id = commands.create_quotation(session, document_id, start, end).quotation_id
    return SingleBuilt(path, document_id, quotation_id)


def activate_window(window: MainWindow, qapp: QApplication) -> None:
    window.resize(1280, 720)
    window.show()
    window.raise_()
    window.activateWindow()
    settle(qapp, 4)


def open_project(
    window: MainWindow,
    prompts: FakePrompts,
    qapp: QApplication,
    wait: Wait,
    built: Built | SingleBuilt,
    *,
    quotation_count: int = 2,
) -> None:
    prompts.open = built.path
    window.action_open.trigger()
    wait(lambda: window.idle and window._project_open and window.documents.count() == 1)
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window._binding is not None and window.document_quotations.count() == quotation_count)
    settle(qapp, 4)


def point_for_position(window: MainWindow, cp: int, *, text: str = TEXT) -> QPoint:
    view = window.text_view
    document = view.document()
    start = u16(text, cp)
    cursor = QTextCursor(document)
    cursor.setPosition(start)
    first = view.cursorRect(cursor)
    cursor.setPosition(min(start + 1, document.characterCount() - 1))
    second = view.cursorRect(cursor)
    width = max(1, second.left() - first.left())
    return QPoint(first.left() + width // 2, first.center().y())


def click_cp(window: MainWindow, qapp: QApplication, cp: int) -> None:
    point = point_for_position(window, cp)
    QTest.mouseClick(window.text_view.viewport(), Qt.MouseButton.LeftButton, pos=point)
    settle(qapp, 4)


def select_cp_text(window: MainWindow, start: int, end: int) -> None:
    cursor = window.text_view.textCursor()
    cursor.setPosition(u16(TEXT, start))
    cursor.setPosition(u16(TEXT, end), QTextCursor.MoveMode.KeepAnchor)
    window.text_view.setTextCursor(cursor)


def quotation_backgrounds(window: MainWindow) -> list[QColor]:
    return [selection.format.background().color() for selection in window.text_view.extraSelections()]


def request_ids(window: MainWindow, name: str) -> list[int]:
    return sorted({request_id for request_id, kind, _ in window.request_log if kind == name})


def current_quotation_row(window: MainWindow) -> int:
    return window.document_quotations.currentRow()


def active_range(window: MainWindow) -> tuple[int, int] | None:
    return window.text_view.active_range


def tick_rows(image: QImage, x0: int, x1: int, color: QColor) -> set[int]:
    rows: set[int] = set()
    for x in range(max(0, x0), min(image.width(), x1)):
        for y in range(image.height()):
            if QColor(image.pixel(x, y)) == color:
                rows.add(y)
    return rows


def test_theme_tokens_define_light_and_dark_colors_exactly() -> None:
    assert LIGHT_QUOTATION_TOKENS.resting_background == "#FEF9E7"
    assert LIGHT_QUOTATION_TOKENS.resting_underline == "#FCD34D"
    assert LIGHT_QUOTATION_TOKENS.active_background == "#EEF7FC"
    assert LIGHT_QUOTATION_TOKENS.outline == "#60A5FA"
    assert LIGHT_QUOTATION_TOKENS.tick == "#0284C7"
    assert DARK_QUOTATION_TOKENS.resting_background == "#262115"
    assert DARK_QUOTATION_TOKENS.resting_underline == "#92400E"
    assert DARK_QUOTATION_TOKENS.active_background == "#23475E"
    assert DARK_QUOTATION_TOKENS.outline == "#7AA2F7"
    assert DARK_QUOTATION_TOKENS.tick == "#38BDF8"
    assert HIGHLIGHT.name() == "#fef9e7" and HIGHLIGHT_SELECTED.name() == "#eef7fc"
    light = QPalette()
    light.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
    dark = QPalette()
    dark.setColor(QPalette.ColorRole.Base, QColor("#1e1e1e"))
    assert tokens_for_palette(light) == LIGHT_QUOTATION_TOKENS
    assert tokens_for_palette(dark) == DARK_QUOTATION_TOKENS


def test_single_click_selects_quotation_and_single_click_outside_clears(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    # Resting quotations: calm cream tint + subtle underline, no popover.
    backgrounds = quotation_backgrounds(window)
    assert backgrounds == [HIGHLIGHT, HIGHLIGHT]
    assert all(s.format.underlineColor().name() == "#fcd34d" for s in window.text_view.extraSelections())
    assert not window.quotation_popover.isVisible()

    click_cp(window, qapp, LOW_START + 2)
    cursor = window.text_view.textCursor()
    assert cursor.hasSelection()
    assert (cursor.selectionStart(), cursor.selectionEnd()) == (u16(TEXT, LOW_START), u16(TEXT, LOW_END))
    row = current_quotation_row(window)
    assert row >= 0
    assert window.document_quotations.item(row).data(ID_ROLE) == str(built.low_quotation_id)
    assert active_range(window) == (u16(TEXT, LOW_START), u16(TEXT, LOW_END))
    active_backgrounds = quotation_backgrounds(window)
    assert HIGHLIGHT_SELECTED in active_backgrounds and HIGHLIGHT in active_backgrounds
    assert window.quotation_popover.isVisible()

    # Popover is the three-section frame and shows the active quotation's label, codes and add button.
    popover = window.quotation_popover
    assert popover.frameShape() == popover.Shape.StyledPanel
    title = popover.findChild(QLabel, "quotationPopoverLabel")
    assert title is not None
    assert title.text() == messages.quotation_popover_label(LOW_START, LOW_END)
    assert popover.menu_button.text() == "..."
    assert popover.add_code_button.text() == messages.QUOTATION_POPOVER_ADD_CODE
    assert popover.header.objectName() == "quotationPopoverHeader"
    assert popover.body.objectName() == "quotationPopoverBody"
    assert popover.footer.objectName() == "quotationPopoverFooter"
    rows = [label.text() for label in popover.findChildren(QLabel, "quotationPopoverCodeLabel")]
    assert rows == ["1. Tema_A", "2. Tema_B"]

    # The custom painter draws the dashed outline and boundary ticks around the active box.
    box = window.text_view.active_box()
    assert box is not None
    image = window.text_view.viewport().grab().toImage()
    colors = {QColor(image.pixel(x, y)).name() for y in range(image.height()) for x in range(image.width())}
    assert LIGHT_QUOTATION_TOKENS.outline.lower() in colors
    assert LIGHT_QUOTATION_TOKENS.tick.lower() in colors
    assert box.bounding.width() > 1 and box.bounding.height() > 1

    # Single click on unhighlighted text clears the active quotation and hides the popover.
    click_cp(window, qapp, OUTSIDE_POS)
    assert not window.quotation_popover.isVisible()
    assert active_range(window) is None
    assert current_quotation_row(window) == -1
    assert quotation_backgrounds(window) == [HIGHLIGHT, HIGHLIGHT]
    assert not window.text_view.textCursor().hasSelection()


def test_popover_anchors_above_and_falls_back_below_at_top_viewport_edge(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    click_cp(window, qapp, LOW_START + 2)
    lower_box = window.text_view.active_box()
    assert lower_box is not None
    popover = window.quotation_popover
    assert popover.isVisible()
    assert popover.geometry().bottom() < round(lower_box.bounding.top())
    assert abs(popover.x() - round(lower_box.bounding.left())) <= 1

    click_cp(window, qapp, TOP_START + 2)
    top_box = window.text_view.active_box()
    assert top_box is not None
    assert popover.isVisible()
    assert popover.y() >= round(top_box.bounding.bottom())

    QTest.keyClick(window.text_view, Qt.Key.Key_Escape)
    settle(qapp, 3)
    assert not popover.isVisible()
    assert active_range(window) is None
    assert current_quotation_row(window) == -1
    assert quotation_backgrounds(window) == [HIGHLIGHT, HIGHLIGHT]


def test_double_click_clears_active_state_and_keeps_native_word_selection(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    viewport = window.text_view.viewport()
    click_cp(window, qapp, LOW_START + 2)
    assert window.quotation_popover.isVisible()
    double_point = point_for_position(window, 2)
    QTest.mouseDClick(viewport, Qt.MouseButton.LeftButton, pos=double_point)
    settle(qapp, 4)
    assert not window.quotation_popover.isVisible()
    assert active_range(window) is None
    assert current_quotation_row(window) == -1
    assert quotation_backgrounds(window) == [HIGHLIGHT, HIGHLIGHT]
    native = window.text_view.textCursor()
    assert native.hasSelection() and native.selectedText() == "Tomemos"


def test_drag_clears_active_state_and_keeps_native_dragged_selection(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    viewport = window.text_view.viewport()
    click_cp(window, qapp, LOW_START + 2)
    assert window.quotation_popover.isVisible()
    start_point = point_for_position(window, 2)
    mid_point = point_for_position(window, 4)
    end_point = point_for_position(window, 5)
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start_point)
    for point in (mid_point, end_point):
        move = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(point),
            QPointF(viewport.mapToGlobal(point)),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(viewport, move)
    settle(qapp, 3)
    assert not window.quotation_popover.isVisible()
    assert active_range(window) is None
    assert current_quotation_row(window) == -1
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=end_point)
    settle(qapp, 3)
    dragged = window.text_view.textCursor()
    assert dragged.hasSelection()
    assert dragged.selectionStart() <= u16(TEXT, 2) and dragged.selectionEnd() >= u16(TEXT, 5)
    assert dragged.selectedText() == "mem"
    assert quotation_backgrounds(window) == [HIGHLIGHT, HIGHLIGHT]


def test_popover_add_code_opens_picker_for_active_quotation_without_duplicates(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    click_cp(window, qapp, TOP_START + 2)
    popover = window.quotation_popover
    assert popover.isVisible()
    empty = popover.findChild(QLabel, "quotationPopoverEmpty")
    assert empty is not None and empty.text() == messages.QUOTATION_POPOVER_EMPTY_CODES
    prompts.code_picks.append(ExistingCodePick(built.code_a))
    popover.add_code_button.click()
    wait(
        lambda: (
            window.idle
            and any(coding.code_id == built.code_a for coding in window._quotations[built.top_quotation_id].codings)
            and popover.findChild(QLabel, "quotationPopoverCodeLabel") is not None
        )
    )
    settle(qapp, 3)
    labels = [label.text() for label in popover.findChildren(QLabel, "quotationPopoverCodeLabel")]
    assert labels == ["1. Tema_A"]
    assert request_ids(window, "CreateQuotation") == []
    assert len(request_ids(window, "ApplyCode")) == 1
    assert query(built.path, "SELECT count(*) FROM quotation") == [(2,)]
    assert query(
        built.path,
        "SELECT count(*) FROM coding WHERE quotation_id = ? AND code_id = ?",
        (str(built.top_quotation_id), str(built.code_a)),
    ) == [(1,)]


def test_multiline_quotation_ticks_are_painted_only_within_their_own_line(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_single(tmp_path, MULTILINE_TEXT, MULTILINE_START, MULTILINE_END, name="multiline.aspicio")
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built, quotation_count=1)
    click_cp(window, qapp, MULTILINE_START + 2)
    assert window.quotation_popover.isVisible()
    box = window.text_view.active_box()
    assert box is not None
    assert box.start_rect.top() < box.end_rect.top()
    assert box.bounding.height() > box.start_rect.height() * 1.5

    image = window.text_view.viewport().grab().toImage()
    ratio = image.devicePixelRatio()

    def px(value: float) -> int:
        return round(value * ratio)

    tick = QColor(LIGHT_QUOTATION_TOKENS.tick)
    start_rows = tick_rows(image, px(box.start_rect.left() - 2.0), px(box.start_rect.left()), tick)
    end_rows = tick_rows(image, px(box.end_rect.right()), px(box.end_rect.right() + 2.0), tick)
    assert start_rows and end_rows
    assert min(start_rows) >= px(box.start_rect.top()) - 1
    assert max(start_rows) <= px(box.start_rect.top() + box.start_rect.height()) + 1
    assert min(end_rows) >= px(box.end_rect.top()) - 1
    assert max(end_rows) <= px(box.end_rect.top() + box.end_rect.height()) + 1
    assert max(start_rows) < min(end_rows)


def test_clicking_popover_header_body_and_frame_keeps_the_active_quotation(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    click_cp(window, qapp, LOW_START + 2)
    popover = window.quotation_popover
    assert popover.isVisible()
    expected_range = (u16(TEXT, LOW_START), u16(TEXT, LOW_END))
    expected_row = current_quotation_row(window)
    assert expected_row >= 0 and active_range(window) == expected_range
    code_label = popover.findChild(QLabel, "quotationPopoverCodeLabel")
    assert code_label is not None
    for target, point in (
        (popover.header, popover.header.rect().center()),
        (popover.title_label, popover.title_label.rect().center()),
        (code_label, code_label.rect().center()),
        (popover, QPoint(2, 2)),
    ):
        QTest.mouseClick(target, Qt.MouseButton.LeftButton, pos=point)
        settle(qapp, 3)
        assert popover.isVisible()
        assert active_range(window) == expected_range
        assert current_quotation_row(window) == expected_row
        cursor = window.text_view.textCursor()
        assert cursor.hasSelection()
        assert (cursor.selectionStart(), cursor.selectionEnd()) == expected_range


def test_astral_character_before_quotation_maps_utf16_and_code_points_on_click(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_single(tmp_path, ASTRAL_TEXT, ASTRAL_START, ASTRAL_END, name="astral.aspicio")
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built, quotation_count=1)
    point = point_for_position(window, ASTRAL_START + 2, text=ASTRAL_TEXT)
    QTest.mouseClick(window.text_view.viewport(), Qt.MouseButton.LeftButton, pos=point)
    settle(qapp, 4)
    expected = (u16(ASTRAL_TEXT, ASTRAL_START), u16(ASTRAL_TEXT, ASTRAL_END))
    assert expected[0] > ASTRAL_START
    cursor = window.text_view.textCursor()
    assert cursor.hasSelection()
    assert (cursor.selectionStart(), cursor.selectionEnd()) == expected
    assert active_range(window) == expected
    title = window.quotation_popover.findChild(QLabel, "quotationPopoverLabel")
    assert title is not None
    assert title.text() == messages.quotation_popover_label(ASTRAL_START, ASTRAL_END)


def test_theme_switch_with_active_quotation_reapplies_and_restores_fresh_palette(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    original_palette = QPalette(window.palette())
    click_cp(window, qapp, LOW_START + 2)
    assert active_range(window) is not None
    dark = QPalette()
    dark.setColor(QPalette.ColorRole.Window, QColor("#1e1e1e"))
    dark.setColor(QPalette.ColorRole.Base, QColor("#1e1e1e"))
    dark.setColor(QPalette.ColorRole.Button, QColor("#2a2a2a"))
    dark.setColor(QPalette.ColorRole.WindowText, QColor("#ffffff"))
    dark.setColor(QPalette.ColorRole.Text, QColor("#ffffff"))
    dark.setColor(QPalette.ColorRole.Highlight, QColor("#0078d4"))
    dark.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    window.setPalette(dark)
    QApplication.sendEvent(window, QEvent(QEvent.Type.ApplicationPaletteChange))
    settle(qapp, 4)
    assert window.text_view.palette().color(QPalette.ColorRole.Highlight) == QColor(
        DARK_QUOTATION_TOKENS.active_background
    )
    active_colors = [selection.format.background().color() for selection in window.text_view.extraSelections()]
    assert QColor(DARK_QUOTATION_TOKENS.active_background) in active_colors
    item = window.document_quotations.item(0)
    border = window.document_quotations.palette().color(QPalette.ColorRole.WindowText)
    assert item.icon().pixmap(12, 12).toImage().pixelColor(0, 0) == border

    click_cp(window, qapp, OUTSIDE_POS)
    assert active_range(window) is None
    assert window.text_view.palette().color(QPalette.ColorRole.Highlight) == QColor("#0078d4")
    window.setPalette(original_palette)
    QApplication.sendEvent(window, QEvent(QEvent.Type.ApplicationPaletteChange))
    settle(qapp, 4)
    assert window.text_view.palette().color(QPalette.ColorRole.Highlight) == original_palette.color(
        QPalette.ColorRole.Highlight
    )


def test_random_pastel_color_non_repetition_for_new_quotations(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    rng = random.Random(7)
    previous: str | None = None
    for _ in range(40):
        color = random_pastel_color(previous, rng)
        assert color in PASTEL_QUOTATION_COLORS
        assert color != previous
        previous = color

    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    last_before = window._last_quotation_color
    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    select_cp_text(window, TEXT.index("palabra"), TEXT.index(" fuera"))
    QTest.keyClick(window.text_view, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    wait(lambda: window.idle and window.document_quotations.count() == 3)
    first_id = QuotationId(str(window.document_quotations.currentItem().data(ID_ROLE)))
    first_color = window.quotation_color(first_id)
    assert first_color is not None and first_color in PASTEL_QUOTATION_COLORS
    assert first_color != last_before
    settle(qapp, 2)

    select_cp_text(window, TEXT.index("nota"), TEXT.index(" de"))
    QTest.keyClick(window.text_view, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    wait(lambda: window.idle and window.document_quotations.count() == 4)
    second_id = QuotationId(str(window.document_quotations.currentItem().data(ID_ROLE)))
    second_color = window.quotation_color(second_id)
    assert second_color is not None and second_color in PASTEL_QUOTATION_COLORS
    assert second_color != first_color
    settle(qapp, 2)
    for row in range(window.document_quotations.count()):
        item = window.document_quotations.item(row)
        color = item.data(QUOTATION_COLOR_ROLE)
        assert color in PASTEL_QUOTATION_COLORS
        assert not item.icon().isNull()
