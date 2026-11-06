"""Stage 6a regression, normal group: after a cross-document navigation the target is inside the viewport.

A moderate synthetic document (1,000 paragraphs, about 85 k code points) replaces a short one. With Qt's default
"scroll bar as needed" policy the bar appeared only after the long document was laid out; that narrowed the viewport,
re-wrapped the text and moved the scroll position that navigation had just computed, so a target at or beyond about half
of the document ended up outside the view (found by the large-document tests, ``test_ui_large_document.py``, which stay
the authoritative cases). The window keeps its vertical scroll bar present, so the viewport width must not change when a
document is replaced, and the target must be visible once the event loop has settled. This test was seen failing with
the default policy before the correction, but only partly because of off-screen navigation: at 0.5 and 0.75 the
target's line was cut off by the bottom edge (a real navigation failure); at 0.9 and 0.999 the target was still inside
the viewport and only the viewport-width assertion failed; the policy guard test fails by construction. The four
cases in ``test_ui_large_document.py`` remain the authoritative navigation regression.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication

from aspicioqda.app import commands
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.ids import CodeId
from aspicioqda.ui.main_window import ID_ROLE, MainWindow

type Wait = Callable[[Callable[[], bool]], None]

WORDS = (
    "lorem",
    "ipsum",
    "dolor",
    "sit",
    "amet",
    "consectetur",
    "adipiscing",
    "elit",
    "sed",
    "do",
    "eiusmod",
    "tempor",
)
PARAGRAPHS = 1_000
SHORT_TEXT = "Entrevista corta\nsegunda l\u00ednea\n"
FRACTIONS = (0.5, 0.75, 0.9, 0.999)


def paragraph(index: int) -> str:
    words = " ".join(WORDS[(index + k) % len(WORDS)] for k in range(40 + (index * 7) % 25))
    return words + (" \U0001f600" if index % 10 == 0 else "")  # astral characters shift the UTF-16 positions


def long_text() -> str:
    return "\n".join(paragraph(i) for i in range(PARAGRAPHS))


def u16(text: str, cp: int) -> int:
    return len(text[:cp].encode("utf-16-le")) // 2


class Built:
    def __init__(
        self, path: Path, code: CodeId, short_id: str, long_id: str, targets: dict[float, tuple[str, int, int]]
    ) -> None:
        self.path, self.code, self.short_id, self.long_id, self.targets = path, code, short_id, long_id, targets


def build_project(folder: Path) -> Built:
    path = folder / "visibilidad.aspicio"
    created = ProjectSession.create(path, project_name="Proyecto sint\u00e9tico", author_name="Autora sint\u00e9tica")
    assert isinstance(created, SessionOpened)
    session = created.session
    try:
        code = commands.create_code(session, "Tema")
        short = folder / "corto.txt"
        short.write_bytes(SHORT_TEXT.encode())
        short_report = commands.import_text_document(session, short, name="corto")
        first = commands.create_quotation(session, short_report.document_id, 0, 8)
        commands.apply_code(session, first.quotation_id, code)
        big = folder / "largo.txt"
        text = long_text()
        big.write_bytes(text.encode())
        long_report = commands.import_text_document(session, big, name="largo")
        starts = [0]
        for i in range(PARAGRAPHS - 1):
            starts.append(starts[-1] + len(paragraph(i)) + 1)
        targets: dict[float, tuple[str, int, int]] = {}
        for fraction in FRACTIONS:
            start = starts[int(PARAGRAPHS * fraction)] + 5
            made = commands.create_quotation(session, long_report.document_id, start, start + 20)
            commands.apply_code(session, made.quotation_id, code)
            targets[fraction] = (made.quotation_id, start, start + 20)
        return Built(path, code, short_report.document_id, long_report.document_id, targets)
    finally:
        session.close()


def test_the_vertical_scroll_bar_is_always_present(window: MainWindow, qapp: QApplication) -> None:
    """Mechanism guard (not a reproduction): the policy that keeps the viewport width constant."""
    window.resize(1100, 520)
    window.show()
    qapp.processEvents()
    bar = window.text_view.verticalScrollBar()
    assert window.text_view.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOn
    assert bar.isVisible() and window.text_view.document().isEmpty()  # present even with no text at all


@pytest.mark.parametrize("fraction", FRACTIONS)
def test_the_target_of_a_cross_document_navigation_is_visible_and_the_viewport_width_is_stable(
    window: MainWindow, qapp: QApplication, prompts: Any, wait: Wait, tmp_path: Path, fraction: float
) -> None:
    built = build_project(tmp_path)
    window.resize(1100, 520)
    window.show()
    prompts.open = built.path
    window.action_open.trigger()
    wait(lambda: window.idle and window.documents.count() == 2)

    def show(document_id: str) -> None:
        row = next(r for r in range(window.documents.count()) if window.documents.item(r).data(ID_ROLE) == document_id)
        window.documents.setCurrentRow(row)
        wait(lambda: window.idle and window._binding is not None and window._binding.document_id == document_id)

    show(built.short_id)
    width_short = window.text_view.viewport().width()
    identifier, start, end = built.targets[fraction]
    assert window.codes.select_code(built.code)

    def listed() -> bool:
        rows = (str(window.coded_quotations.item(r).data(ID_ROLE)) for r in range(window.coded_quotations.count()))
        return window.idle and identifier in set(rows)

    wait(listed)
    coded = window.coded_quotations
    row = next(r for r in range(coded.count()) if coded.item(r).data(ID_ROLE) == identifier)
    window.coded_quotations.setCurrentRow(row)
    window.go_to_coded_quotation()
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == built.long_id)

    view, text = window.text_view, long_text()
    assert view.textCursor().position() == u16(text, start)  # the stored range, in UTF-16 units
    end_cursor = QTextCursor(view.document())
    end_cursor.setPosition(u16(text, end))
    viewport = view.viewport().rect()
    first, last = view.cursorRect(), view.cursorRect(end_cursor)
    assert viewport.contains(first) and viewport.contains(last), (
        f"target at {fraction} is outside the viewport: cursor rect top {first.top()}, viewport height "
        f"{viewport.height()}, first visible block {view.firstVisibleBlock().blockNumber()}"
    )
    assert view.viewport().width() == width_short  # the viewport did not change width when the long document came
