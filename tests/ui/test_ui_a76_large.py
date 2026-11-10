"""The document filter on the large synthetic project (Stage A7.6; large group, offscreen Qt, synthetic data only).

A private copy of the pinned large project (a 1.9 M code point document with 5,000 quotations, a huge single-paragraph
document and a short one) receives about 300 more small documents, 40 groups of 60 members, 20 typed attributes with
values on most documents and a text attribute **Corpus** that separates the three large documents from the rest, all
through the application commands. Then:

- filters equal an independent SQL oracle (``EXISTS`` / ``NOT EXISTS``) on seeded combinations, with the options' counts
  checked the same way; the timings are printed (measurements, no thresholds);
- with a filter that **excludes** the 1.9 M code point document, navigation to its late quotations (0.75 and 0.999 of
  the document) still lands on the exact UTF-16 position, inside the viewport and painted, the excluded row is marked
  **Fuera del filtro**, and neither the window nor the text viewport changes width;
- applying and clearing a filter while that document is displayed changes neither its 5,000 highlight ranges, nor the
  emphasized quotation, nor the cursor, nor the scroll position (the highlighting implementation is not touched).
"""

import random
import time
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication
from tests.app.test_app_document_filters import oracle_ids, oracle_rows
from tests.ui.test_ui_large_document import (
    OpenOnly,
    drawn,
    lock_is_free,
    navigate_and_check_painted,
    open_in,
    pump,
    select_row,
    show_document,
)

from aspicioqda.app.attributes import create_attribute, set_document_attributes
from aspicioqda.app.document_filters import document_filter_options, filter_documents
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.session import ProjectSession, SessionOpened, session_store
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.ids import AttributeId, DocumentGroupId, DocumentId, RevisionId, new_id
from aspicioqda.domain.records import Document, SourceRevision, Timestamp
from aspicioqda.storage import repo
from aspicioqda.text.canonical import canonicalize
from aspicioqda.text.hashing import sha256_bytes, sha256_text
from aspicioqda.text.limits import TextLimits
from aspicioqda.ui import messages
from aspicioqda.ui.main_window import ID_ROLE, MainWindow

pytestmark = pytest.mark.large

SIZES = [(1100, 520), (1280, 720)]
SMALL_DOCUMENTS = 297  # with the three large ones: 300 documents
GROUPS = 40
ATTRIBUTES = 20
KINDS = (AttributeType.TEXT, AttributeType.NUMBER, AttributeType.DATE, AttributeType.BOOLEAN)
POOLS = {
    AttributeType.TEXT: ["a", "b", "caf\u00e9", "cafe\u0301", "  ", "otro texto"],
    AttributeType.NUMBER: ["0", "1", "-2.5", "1234567890123456789012345678", "1234567890123456789012345679"],
    AttributeType.DATE: ["2026-01-01", "2026-06-15", "2026-12-31", "0001-01-01"],
    AttributeType.BOOLEAN: ["true", "false"],
}


STAMP = Timestamp("2026-11-04T09:15:00.250Z")


def add_small_documents(session: ProjectSession, count: int) -> list[DocumentId]:
    """Setup: ``count`` small synthetic documents in one transaction (a normal import takes a backup every time)."""
    store, author = session_store(session)
    ids: list[DocumentId] = []
    with store.transaction() as tx:
        for index in range(count):
            raw = f"Documento sint\u00e9tico {index}\nsegunda l\u00ednea\n".encode()
            canonical = canonicalize(raw, TextLimits(max_input_bytes=4096, max_code_points=4096))
            doc = Document(DocumentId(new_id()), f"Peque\u00f1o {index:03d}", "", STAMP, author, STAMP, author)
            rev = SourceRevision(
                RevisionId(new_id()), doc.id, 1, raw, sha256_bytes(raw), "d.txt", "txt", None, "utf-8",
                canonical.had_bom, canonical.eol_style, canonical.text, sha256_text(canonical.text),
                canonical.cp_length, canonical.nfc_stable, STAMP,
            )  # fmt: skip
            repo.insert_document(tx, doc, rev)
            ids.append(doc.id)
    return ids


class World:
    """What the module fixture built: the copied project and the ids a test needs."""

    def __init__(self, path: Path, documents: list[DocumentId], groups: list[DocumentGroupId]) -> None:
        self.path, self.documents, self.groups = path, documents, groups
        self.attributes: list[tuple[AttributeId, AttributeType]] = []
        self.corpus: AttributeId = AttributeId("")


class FilterPrompts(OpenOnly):
    """Real prompts except the filter dialog, which is scripted (a modal dialog would block the test)."""

    def __init__(self) -> None:
        super().__init__()
        self.filter_choices: list[DocumentFilter | None] = []

    def choose_document_filter(self, parent: Any, options: Any, current: DocumentFilter) -> DocumentFilter | None:
        return self.filter_choices.pop(0) if self.filter_choices else None


@pytest.fixture(scope="module")
def world(lp: ModuleType, large_project: Any, tmp_path_factory: pytest.TempPathFactory) -> World:
    folder = tmp_path_factory.mktemp("a76_large")
    copied: Path = lp.copy_closed_project(large_project.path, folder / "copia")
    opened = ProjectSession.open(copied)
    assert isinstance(opened, SessionOpened)
    session = opened.session
    try:
        large = [DocumentId(d.document_id) for d in (large_project.main, large_project.paragraph, large_project.small)]
        documents = list(large) + add_small_documents(session, SMALL_DOCUMENTS)
        rng = random.Random(7_653_391)
        groups = [create_document_group(session, f"Grupo \u00e1 {n:02d}") for n in range(GROUPS)]
        for group in groups:
            members = rng.sample(documents, 60)
            set_group_members(session, group, expected_members=(), members=members)
        built = World(copied, documents, groups)
        built.attributes = [
            (create_attribute(session, f"Atributo {n:02d}", KINDS[n % 4]), KINDS[n % 4]) for n in range(ATTRIBUTES)
        ]
        built.corpus = create_attribute(session, "Corpus", AttributeType.TEXT)
        for position, document in enumerate(documents):
            changes: dict[AttributeId, str | None] = {}
            for attribute, kind in built.attributes:
                if rng.random() < 0.7:  # the rest keep no row: "missing"
                    changes[attribute] = rng.choice(POOLS[kind])
            if position == 0:
                changes[built.corpus] = "grande"
            elif position == 1:
                changes[built.corpus] = "parrafo"
            else:
                changes[built.corpus] = "corto"
            set_document_attributes(session, document, expected_values={}, changes=changes)
    finally:
        session.close()
    return built


# --- the filter against the independent oracle ------------------------------------------------------------------------


def test_filters_on_the_300_document_project_equal_the_independent_oracle_and_the_options_equal_their_counts(
    world: World,
) -> None:
    opened = ProjectSession.open(world.path)
    assert isinstance(opened, SessionOpened)
    session = opened.session
    try:
        rng = random.Random(20_261_109)
        started = time.perf_counter()
        options = document_filter_options(session)
        options_ms = (time.perf_counter() - started) * 1000
        assert options.document_count == 300 == len(oracle_rows(world.path, "SELECT id FROM document"))
        for group in options.groups:
            (count,) = oracle_rows(
                world.path, "SELECT count(*) FROM document_group_member WHERE group_id = ?", (group.group_id,)
            )[0]
            assert group.member_count == count == 60
        for offered in options.attributes:
            expected = oracle_rows(
                world.path,
                "SELECT value, count(*) FROM document_attribute_value WHERE attribute_id = ? GROUP BY value",
                (offered.attribute_id,),
            )
            assert {(c.value, c.count) for c in offered.values} == {(v, n) for v, n in expected}
            assert offered.missing_count == 300 - sum(n for _v, n in expected)
        timings: list[float] = []
        checked = nonempty = 0
        for _ in range(150):
            groups = {g for g in world.groups if rng.random() < 0.1}
            conditions: dict[AttributeId, tuple[set[str], bool]] = {}
            for attribute, kind in world.attributes:
                if rng.random() < 0.15:
                    picked = {v for v in POOLS[kind] if rng.random() < 0.5}
                    missing = rng.random() < 0.3
                    if picked or missing:
                        conditions[attribute] = (picked, missing)
            criteria = DocumentFilter.of(
                groups, [AttributeCondition(a, frozenset(v), m) for a, (v, m) in conditions.items()]
            )
            started = time.perf_counter()
            found = filter_documents(session, criteria)
            timings.append((time.perf_counter() - started) * 1000)
            expected_ids = oracle_ids(world.path, groups, conditions)
            assert list(found.document_ids) == expected_ids, (groups, conditions)
            assert found.total == 300
            checked += 1
            nonempty += bool(expected_ids)
        assert checked == 150 and nonempty > 20
        timings.sort()
        print(
            f"A7.6 large oracle: options {options_ms:.1f} ms; filter_documents on 300 documents x150: "
            f"median {timings[len(timings) // 2]:.1f} ms, max {timings[-1]:.1f} ms"
        )
    finally:
        session.close()


# --- navigation and highlighting with an active filter -------------------------------------------------------------


@pytest.fixture(scope="module", params=SIZES, ids=[f"{w}x{h}" for w, h in SIZES])
def a76_window(
    request: pytest.FixtureRequest, qapp: QApplication, world: World
) -> Iterator[tuple[MainWindow, FilterPrompts]]:
    """A window created at its size before it is shown and the project opened (as the Stage 6a and A7.5 tests do)."""
    prompts = FilterPrompts()
    window = MainWindow(prompts=prompts)
    window.resize(*request.param)
    window.show()
    open_in(window, prompts, qapp, world.path)
    pump(qapp, lambda: window.idle and window.groups.count() == GROUPS and window.documents.count() == 300)
    yield window, prompts
    window.close()
    assert window.worker.isFinished()
    assert lock_is_free(world.path)
    window.deleteLater()
    qapp.processEvents()


def geometry(window: MainWindow) -> tuple[int, int]:
    return window.width(), window.text_view.viewport().width()


def only_corto(world: World) -> DocumentFilter:
    return DocumentFilter.of([], [AttributeCondition(world.corpus, frozenset({"corto"}), False)])


def apply(window: MainWindow, prompts: FilterPrompts, qapp: QApplication, criteria: DocumentFilter) -> float:
    started = time.perf_counter()
    prompts.filter_choices.append(criteria)
    window.action_filter_documents.trigger()
    pump(qapp, lambda: window.idle and window._filter == criteria and window._filter_state == "ready")
    return (time.perf_counter() - started) * 1000


def clear(window: MainWindow, qapp: QApplication) -> None:
    window.action_clear_filter.trigger()
    pump(qapp, lambda: window.idle)


def visible_names(window: MainWindow) -> list[str]:
    return [
        window.documents.item(r).text() for r in range(window.documents.count()) if not window.documents.isRowHidden(r)
    ]


@pytest.mark.parametrize("fraction", [0.75, 0.999])
def test_a_late_target_in_a_document_the_filter_excludes_is_visible_exact_and_painted(
    a76_window: tuple[MainWindow, FilterPrompts],
    qapp: QApplication,
    world: World,
    large_project: Any,
    lc: ModuleType,
    fraction: float,
) -> None:
    window, prompts = a76_window
    show_document(window, qapp, large_project.small.document_id)
    elapsed = apply(window, prompts, qapp, only_corto(world))
    assert len(visible_names(window)) == 298 and window.filter_summary.text() == "Filtro: 298 de 300"
    before = geometry(window)
    navigate_and_check_painted(window, qapp, large_project, lc, large_project.small.document_id, fraction)
    assert geometry(window) == before  # neither the window nor the text viewport changed width
    main_row = next(
        r
        for r in range(window.documents.count())
        if window.documents.item(r).data(ID_ROLE) == large_project.main.document_id
    )
    assert window.documents.item(main_row).text().endswith(messages.OUTSIDE_FILTER)  # opened, excluded, marked
    assert window.filter_summary.text() == "Filtro: 298 de 300"  # and not counted
    assert window.document_quotations.count() == 5_000
    print(f"A7.6 large: filter applied and shown in {elapsed:.0f} ms (fraction {fraction})")
    show_document(window, qapp, large_project.small.document_id)
    assert len(visible_names(window)) == 298  # the large document is hidden again once it is left
    clear(window, qapp)
    assert len(visible_names(window)) == 300


def test_applying_and_clearing_a_filter_leaves_the_highlights_the_cursor_and_the_scroll_untouched(
    a76_window: tuple[MainWindow, FilterPrompts], qapp: QApplication, world: World, large_project: Any
) -> None:
    window, prompts = a76_window
    show_document(window, qapp, large_project.main.document_id)
    select_row(window.document_quotations, window.document_quotations.item(3_141).data(ID_ROLE))
    qapp.processEvents()

    def snapshot() -> tuple[Any, ...]:
        view = window.text_view
        return (
            drawn(window),
            view.textCursor().position(),
            view.verticalScrollBar().value(),
            window.document_quotations.currentRow(),
            window._binding.document_id if window._binding is not None else None,
            geometry(window),
        )

    before = snapshot()
    assert len(before[0]) == 5_000 and sum(flag for *_pair, flag in before[0]) == 1
    apply(window, prompts, qapp, only_corto(world))  # the displayed document is now outside the filter
    assert snapshot() == before
    main_row = next(
        r
        for r in range(window.documents.count())
        if window.documents.item(r).data(ID_ROLE) == large_project.main.document_id
    )
    assert window.documents.item(main_row).text().endswith(messages.OUTSIDE_FILTER)
    clear(window, qapp)
    assert snapshot() == before
    assert window.documents.item(main_row).text() == window._document_names[large_project.main.document_id]
