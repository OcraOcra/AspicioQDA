"""The Stage 6a navigation regression repeated under the final A7 user interface (Stage A7.5; large group).

A private copy of the pinned large project (a 1.9 M code point document with 5,000 quotations, a huge single-paragraph
document and a short one) receives ten groups with memberships and thirty typed attributes with values on every
document, through the application commands. The window then repeats the cross-document navigation checks at two window
geometries while the group and attribute panels are populated and their reads run beside the document loads; a pending
attribute read must not change the window or the text viewport, and a late quotation must be visible, exact and painted.
"""

from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication
from tests.ui.test_ui_attributes import Held
from tests.ui.test_ui_large_document import (
    OpenOnly,
    lock_is_free,
    navigate_and_check_painted,
    open_in,
    pump,
    show_document,
)

from aspicioqda.app.attributes import create_attribute, set_document_attributes
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.ids import DocumentId
from aspicioqda.ui.main_window import ID_ROLE, MainWindow

pytestmark = pytest.mark.large

SIZES = [(1100, 520), (1280, 720)]
GROUPS = 10
ATTRIBUTES = 30


@pytest.fixture(scope="module")
def a7_copy(lp: ModuleType, large_project: Any, tmp_path_factory: pytest.TempPathFactory) -> Path:
    copied: Path = lp.copy_closed_project(large_project.path, tmp_path_factory.mktemp("a7_large") / "copia")
    opened = ProjectSession.open(copied)
    assert isinstance(opened, SessionOpened)
    session = opened.session
    try:
        documents = [
            DocumentId(d.document_id) for d in (large_project.main, large_project.paragraph, large_project.small)
        ]
        groups = [create_document_group(session, f"Grupo \u00e1 {n:02d}") for n in range(GROUPS)]
        for n, group in enumerate(groups):
            set_group_members(session, group, expected_members=(), members=documents[: 1 + n % 3])
        kinds = (AttributeType.TEXT, AttributeType.NUMBER, AttributeType.DATE, AttributeType.BOOLEAN)
        samples = ("valor de muestra", "-12.5", "2026-11-07", "true")
        attributes = [create_attribute(session, f"Atributo {n:02d}", kinds[n % 4]) for n in range(ATTRIBUTES)]
        for document in documents:
            changes = {a: samples[n % 4] for n, a in enumerate(attributes)}
            set_document_attributes(session, document, expected_values={}, changes=changes)
    finally:
        session.close()
    return copied


@pytest.fixture(scope="module", params=SIZES, ids=[f"{w}x{h}" for w, h in SIZES])
def a7_window(request: pytest.FixtureRequest, qapp: QApplication, a7_copy: Path) -> Iterator[MainWindow]:
    """A window created at its size before it is shown and the project opened (as the Stage 6a tests do): shrinking a
    window after it has opened lets the main window's layout widen it again, which is independent of A7 (reproduced on
    the commit before A7, ``e833fb2``) and is recorded in the A7.5 closeout evidence."""
    prompts = OpenOnly()
    window = MainWindow(prompts=prompts)
    window.resize(*request.param)
    window.show()
    open_in(window, prompts, qapp, a7_copy)
    pump(qapp, lambda: window.idle and window.groups.count() == GROUPS and window.attributes.rowCount() == ATTRIBUTES)
    yield window
    window.close()
    assert window.worker.isFinished()
    assert lock_is_free(a7_copy)
    window.deleteLater()
    qapp.processEvents()


def geometry(window: MainWindow) -> tuple[int, int]:
    return window.width(), window.text_view.viewport().width()


@pytest.mark.parametrize("fraction", [0.75, 0.999])
def test_a_late_target_is_visible_exact_and_painted_with_populated_group_and_attribute_panels(
    a7_window: MainWindow, qapp: QApplication, large_project: Any, lc: ModuleType, fraction: float
) -> None:
    show_document(a7_window, qapp, large_project.small.document_id)
    pump(qapp, lambda: a7_window.idle and a7_window.doc_attribute_table.rowCount() == ATTRIBUTES)
    before = geometry(a7_window)
    navigate_and_check_painted(a7_window, qapp, large_project, lc, large_project.small.document_id, fraction)
    assert a7_window.doc_attribute_table.rowCount() == ATTRIBUTES  # the settled panel belongs to the document shown
    assert geometry(a7_window) == before  # no change of the window or the text viewport


def test_a_pending_attribute_read_beside_the_large_document_load_changes_no_geometry(
    a7_window: MainWindow, qapp: QApplication, large_project: Any
) -> None:
    show_document(a7_window, qapp, large_project.small.document_id)
    before = geometry(a7_window)
    main = large_project.main.document_id
    with Held(a7_window) as held:
        a7_window.documents.setCurrentRow(
            next(r for r in range(a7_window.documents.count()) if a7_window.documents.item(r).data(ID_ROLE) == main)
        )
        pump(qapp, lambda: len(held.replies) == 2)  # the 1.9 M code point document and its 30 attributes
        assert geometry(a7_window) == before  # while both are still pending
        for reply in (held.of("LoadDocumentAttributes")[0], held.of("LoadDocument")[0]):
            a7_window._on_reply(reply)
            qapp.processEvents()
            assert a7_window.width() == before[0]  # an asynchronous reply never widens the window
    pump(qapp, lambda: a7_window.idle and a7_window._binding is not None and a7_window._binding.document_id == main)
    assert geometry(a7_window) == before and a7_window.doc_attribute_table.rowCount() == ATTRIBUTES
    assert a7_window.document_quotations.count() == 5_000  # the quotation list is complete


def test_rapid_navigation_over_the_three_large_documents_settles_on_the_last_selection(
    a7_window: MainWindow, qapp: QApplication, large_project: Any
) -> None:
    show_document(a7_window, qapp, large_project.small.document_id)
    before = geometry(a7_window)
    ids = [large_project.small.document_id, large_project.paragraph.document_id, large_project.main.document_id]
    for chosen in (ids[0], ids[1], ids[2], ids[0], ids[2], ids[1], ids[0]):
        a7_window.documents.setCurrentRow(
            next(r for r in range(a7_window.documents.count()) if a7_window.documents.item(r).data(ID_ROLE) == chosen)
        )
        qapp.processEvents()
    last = ids[0]
    pump(qapp, lambda: a7_window.idle and a7_window._binding is not None and a7_window._binding.document_id == last)
    assert a7_window._doc_attrs is not None and a7_window._doc_attrs.document_id == last
    assert a7_window.doc_attribute_table.rowCount() == ATTRIBUTES and geometry(a7_window) == before
