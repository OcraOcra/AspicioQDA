r"""Stage A9.2d native GUI acceptance of the retrieval filter of "Citas codificadas". Windows; synthetic data only.

    python -I tools\gui_smoke_a92d.py --scratch <new or empty folder outside the repository> [--shots <folder>]
        [--seeded-defect stale-guard|options-guard]

Runs the real ``MainWindow`` with its real worker thread on the **native Windows Qt platform** (it refuses to run on any
other platform). The real ``RetrievalFilterDialog`` (and, for the navigator, the real ``DocumentFilterDialog``) is
opened modally by the window and driven by a timer set up by this script (it checks boxes and presses buttons, as a
person would); the dialogs that edit groups, attributes and values are scripted answers (their own smoke tests are
A7.3/A7.4's). The project is built through the production application layer under ``--scratch``; every expectation is
read back with an **independent SQL oracle** (a plain read-only ``sqlite3`` connection) that calls no production
filtering function. Scenarios, in order:

 1. open a synthetic project; select the parent code, enable the subcodes (unfiltered retrieval checked)
 2. open the real dialog; cancel changes nothing
 3. documents chosen one by one, then groups and typed conditions added: the combination equals the oracle
 4. a legitimate zero-result filter (an empty group)
 5. a selected value that nobody holds any more stays selected, offered with count 0, zero results
 6. clear the filter: the very same unfiltered retrieval; reapply: the same results again
 7. group membership and attribute values change successfully: the results follow
 8. rename a selected group and a selected attribute: the stable selection is kept
 9. delete a selected group and a selected attribute: explicit reconciliation, banner, results
10. the navigator filter (A7.6) and the retrieval filter are independent; a quotation of a document the navigator hides
    is reached
11. a pending-request transition: held replies delivered in the worst order; stale replies change nothing
12. a failed filtered retrieval clears the list and never falls back to unfiltered quotations; a failed options read
    prunes nothing; a closed project invalidates what was on its way
13. close and reopen: the retrieval filter is gone
14. a reference deleted behind the window's back: the filtered retrieval fails closed (REFERENCE_NOT_FOUND policy) and
    the real dialog lists it under "Ya no existen"
15. the window closes cleanly; the project files are sound and the research data (quotations, codings, revisions)
    was never changed
16. the compact presentation of the retrieval panel (A9.2e) at the real font and column width
17. keyboard-only retrieval details (A9.2f): the Menu key and the Filtros button reach
    "Detalles de la recuperaci\u00f3n": the whole information is readable in a window the keyboard can
    scroll, Escape closes it and the focus returns; nothing is requested of the worker and the layout is unchanged

Prints one JSON object with what was observed; exit status 0 only if every check holds. A scripted smoke test is not a
manual accessibility review and certifies nothing about assistive technology.
"""

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
import time
import traceback
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QContextMenuEvent, QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication, QDialog, QMenu, QPushButton, QWidget

from aspicioqda.app.attributes import create_attribute, document_attributes, set_document_attributes
from aspicioqda.app.commands import apply_code, create_code, create_quotation, import_text_document
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.session import ProjectSession, SessionOpened, session_store
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.errors import ErrorCode
from aspicioqda.domain.ids import AttributeId, CodeId, DocumentGroupId, DocumentId
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER, RetrievalFilter
from aspicioqda.storage.integrity import check_full
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.ui import messages
from aspicioqda.ui.filter_dialog import DocumentFilterDialog, RetrievalFilterDialog
from aspicioqda.ui.main_window import ID_ROLE, MainWindow, QtPrompts, _RetrievalDetailsDialog
from aspicioqda.ui.worker import ErrorInfo, Reply

REPO = Path(__file__).resolve().parents[1]
ASTRAL = chr(0x1F600)
EDUCACION = "Educaci\u00f3n"
EDUCACION_NFD = unicodedata.normalize("NFD", EDUCACION)
DOT = "\u00b7"

# (name, source text). Every text is longer than the quotation ranges below.
DOCUMENTS = tuple(
    (
        name,
        f"Educaci\u00f3n {ASTRAL} acceso gratuito\nCalidad docente y recursos escolares\nFin de {name}\n",
    )
    for name in (
        "Entrevista 01",
        "Entrevista 02",
        "Entrevista 03 \u2014 caf\u00e9",
        "Entrevista 04",
        "Grupo focal 05",
        "Grupo focal 06",
    )
)
RANGES = ((0, 5), (6, 12), (13, 25))  # code points: three quotations per document
CODES = (  # key, name, parent key
    ("E", EDUCACION, None),
    ("A", "Acceso", "E"),
    ("C", "Calidad", "E"),
    ("D", "Docentes", "C"),
    ("S", "Salud", None),
)
CODINGS = (  # per document, per quotation: the codes applied
    (("E",), ("A",), ("S",)),
    (("A", "C"), ("D",), ()),
    (("E", "D"), ("C",), ("S",)),
    (("A",), ("D",), ("E",)),
    (("C",), ("A",), ("S",)),
    (("D",), ("E",), ("A", "S")),
)
GROUPS = {"Norte": (0, 1, 2, 3), "Sur": (2, 3, 4), "Vac\u00edo": (), "Oeste": (1, 4, 5)}
SECTOR = {0: "Salud", 1: EDUCACION, 2: EDUCACION, 3: "Salud", 4: EDUCACION_NFD}
ACTIVO = {0: "true", 1: "false", 2: "true", 3: "true", 4: "false"}
CIFRA = {1: "10", 2: "10", 3: "3.5"}


@dataclass
class World:
    docs: list[DocumentId] = field(default_factory=list)
    codes: dict[str, CodeId] = field(default_factory=dict)
    groups: dict[str, DocumentGroupId] = field(default_factory=dict)
    attributes: dict[str, AttributeId] = field(default_factory=dict)


def build(path: Path, folder: Path) -> World:
    created = ProjectSession.create(path, project_name="Proyecto sintetico", author_name="Autoria sintetica")
    assert isinstance(created, SessionOpened), created
    session = created.session
    world = World()
    try:
        for index, (name, text) in enumerate(DOCUMENTS):
            source = folder / f"doc{index}.txt"
            source.write_bytes(text.encode())
            world.docs.append(import_text_document(session, source, name=name).document_id)
            time.sleep(0.003)  # lists are ordered by (creation time, id): never two in one millisecond
        for key, name, parent in CODES:
            world.codes[key] = create_code(
                session, name, parent_id=None if parent is None else world.codes[parent], is_codable=True
            )
            time.sleep(0.003)
        for doc, per_quotation in zip(world.docs, CODINGS, strict=True):
            for (start, end), code_keys in zip(RANGES, per_quotation, strict=True):
                quotation = create_quotation(session, doc, start, end).quotation_id
                for key in code_keys:
                    apply_code(session, quotation, world.codes[key])
        for name, members in GROUPS.items():
            world.groups[name] = create_document_group(session, name)
            time.sleep(0.003)
            if members:
                set_group_members(
                    session, world.groups[name], expected_members=(), members=[world.docs[i] for i in members]
                )
        for name, kind, plan in (
            ("Sector", AttributeType.TEXT, SECTOR),
            ("Activo", AttributeType.BOOLEAN, ACTIVO),
            ("Cifra", AttributeType.NUMBER, CIFRA),
        ):
            world.attributes[name] = create_attribute(session, name, kind)
            time.sleep(0.003)
            for index, value in plan.items():
                stored = document_attributes(session, world.docs[index]).stored
                set_document_attributes(
                    session,
                    world.docs[index],
                    expected_values=stored,
                    changes={world.attributes[name]: value},
                )
    finally:
        session.close()
    return world


# --- the independent SQL oracle -----------------------------------------------------------------------------------


def query(path: Path, sql: str, parameters: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return [tuple(row) for row in conn.execute(sql, parameters).fetchall()]
    finally:
        conn.close()


type Conditions = dict[str, tuple[set[str], bool]]  # attribute id -> (selected values, include "Sin valor")


@dataclass(frozen=True)
class Expected:
    quotations: list[str]
    direct: int
    matching_codings: int
    unfiltered_total: int
    in_scope: list[str]
    documents_total: int
    documents_with_results: set[str]


def oracle(
    path: Path, code_id: str, include: bool, documents: set[str], groups: set[str], conditions: Conditions
) -> Expected:
    clauses: list[str] = []
    parameters: list[Any] = []
    if documents:
        clauses.append(f"d.id IN ({','.join('?' * len(documents))})")
        parameters += sorted(documents)
    if groups:
        clauses.append(
            "EXISTS (SELECT 1 FROM document_group_member m WHERE m.document_id = d.id"
            f" AND m.group_id IN ({','.join('?' * len(groups))}))"
        )
        parameters += sorted(groups)
    for attribute_id, (values, missing) in sorted(conditions.items()):
        parts: list[str] = []
        if values:
            parts.append(
                "EXISTS (SELECT 1 FROM document_attribute_value v WHERE v.document_id = d.id AND v.attribute_id = ?"
                f" AND v.value IN ({','.join('?' * len(values))}))"
            )
            parameters += [attribute_id, *sorted(values)]
        if missing:
            parts.append(
                "NOT EXISTS (SELECT 1 FROM document_attribute_value v WHERE v.document_id = d.id"
                " AND v.attribute_id = ?)"
            )
            parameters.append(attribute_id)
        clauses.append("(" + " OR ".join(parts) + ")")
    where = " AND ".join(clauses) if clauses else "1"
    if include:
        codes = [
            r[0]
            for r in query(
                path,
                "WITH RECURSIVE sub(id) AS (SELECT ?1 UNION SELECT k.id FROM code k JOIN sub s ON k.parent_id = s.id)"
                " SELECT id FROM sub",
                (code_id,),
            )
        ]
    else:
        codes = [code_id]
    marks = ",".join("?" * len(codes))
    in_scope = [
        r[0]
        for r in query(
            path, f"SELECT d.id FROM document d WHERE {where} ORDER BY d.created_at, d.id", tuple(parameters)
        )
    ]
    ordered = query(
        path,
        "SELECT q.id, q.document_id FROM quotation q"
        f" WHERE q.document_id IN (SELECT d.id FROM document d WHERE {where})"
        f" AND EXISTS (SELECT 1 FROM coding c WHERE c.quotation_id = q.id AND c.code_id IN ({marks}))"
        " ORDER BY (SELECT created_at FROM document d WHERE d.id = q.document_id), q.document_id, q.start_cp, q.end_cp,"
        " q.id",
        (*parameters, *codes),
    )
    ids = [r[0] for r in ordered]
    direct = 0
    matching = 0
    if ids:
        in_marks = ",".join("?" * len(ids))
        matching = query(
            path,
            f"SELECT count(*) FROM coding WHERE code_id IN ({marks}) AND quotation_id IN ({in_marks})",
            (*codes, *ids),
        )[0][0]
        direct = query(
            path,
            f"SELECT count(DISTINCT quotation_id) FROM coding WHERE code_id = ? AND quotation_id IN ({in_marks})",
            (code_id, *ids),
        )[0][0]
    unfiltered = query(
        path,
        "SELECT count(*) FROM quotation q WHERE EXISTS (SELECT 1 FROM coding c WHERE c.quotation_id = q.id"
        f" AND c.code_id IN ({marks}))",
        tuple(codes),
    )[0][0]
    return Expected(
        ids,
        direct,
        matching,
        unfiltered,
        in_scope,
        query(path, "SELECT count(*) FROM document")[0][0],
        {r[1] for r in ordered},
    )


def project_dump(path: Path, tables: list[str] | None = None) -> dict[str, str]:
    """A SHA-256 of the full content of each table (every column, ordered), read through a read-only connection."""
    names = tables or [r[0] for r in query(path, "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
    out: dict[str, str] = {}
    for name in names:
        rows = query(path, f'SELECT * FROM "{name}"')
        out[name] = hashlib.sha256(repr(sorted(map(repr, rows))).encode()).hexdigest()
    return out


# --- the window under test -----------------------------------------------------------------------------------------


class Held:
    """Collect the worker's replies instead of delivering them, so they can be delivered in any order."""

    def __init__(self, window: MainWindow) -> None:
        self.window = window
        self.replies: list[Reply] = []

    def __enter__(self) -> Held:
        self.window.worker.replied.disconnect(self.window._on_reply)
        self.window.worker.replied.connect(self.replies.append)
        return self

    def __exit__(self, *_exc: object) -> None:
        self.window.worker.replied.disconnect(self.replies.append)
        self.window.worker.replied.connect(self.window._on_reply)

    def wait(self, name: str, count: int) -> None:
        """Process events until ``count`` replies to ``name`` are being held."""
        wait_until(QApplication.instance(), lambda: len(self.of(name)) >= count)  # type: ignore[arg-type]

    def of(self, name: str) -> list[Reply]:
        return sorted((r for r in self.replies if type(r.request).__name__ == name), key=lambda r: r.request_id)


class Prompts(QtPrompts):
    """Real filter dialogs (a timer script drives them); scripted answers for the group, attribute and value dialogs."""

    def __init__(self, app: QApplication, shots: Path | None) -> None:
        self.app, self.shots = app, shots
        self.path: Path | None = None
        self.retrieval_steps: list[Callable[[RetrievalFilterDialog], None]] = []
        self.navigator_steps: list[Callable[[DocumentFilterDialog], None]] = []
        self.failures: list[str] = []
        self.group_forms: list[tuple[str, str] | None] = []
        self.member_choices: list[frozenset[int] | None] = []
        self.confirmations: list[bool] = []
        self.attribute_forms: list[tuple[str, str, AttributeType] | None] = []
        self.value_edits: list[dict[AttributeId, str | None] | None] = []
        self.dialogs_opened = 0
        self.details_steps: list[Callable[[Any], None]] = []
        self.details_opened = 0

    def shot(self, widget: QWidget, name: str) -> None:
        if self.shots is not None:
            widget.grab().save(str(self.shots / f"{name}.png"))

    def _drive(self, step: Callable[[Any], None]) -> None:
        def run() -> None:
            modal = self.app.activeModalWidget()
            try:
                assert modal is not None, "no modal dialog is active"
                step(modal)
            except Exception as exc:  # never leave a modal dialog open: the run would hang
                self.failures.append(f"{type(exc).__name__}: {exc}")
                if isinstance(modal, QDialog):
                    modal.reject()

        QTimer.singleShot(300, run)

    def open_project(self, parent: QWidget) -> Path | None:
        return self.path

    def choose_retrieval_filter(self, parent: Any, options: Any, current: Any) -> Any:
        self.dialogs_opened += 1
        self._drive(self.retrieval_steps.pop(0))
        return super().choose_retrieval_filter(parent, options, current)

    def show_retrieval_details(self, parent: QWidget, title: str, text: str) -> None:
        self.details_opened += 1
        self._drive(self.details_steps.pop(0))
        super().show_retrieval_details(parent, title, text)

    def choose_document_filter(self, parent: Any, options: Any, current: Any) -> Any:
        self._drive(self.navigator_steps.pop(0))
        return super().choose_document_filter(parent, options, current)

    def group_form(self, parent: QWidget, title: str, name: str, description: str) -> tuple[str, str] | None:
        return self.group_forms.pop(0)

    def choose_group_members(
        self, parent: QWidget, group_name: str, labels: tuple[str, ...], checked: frozenset[int]
    ) -> frozenset[int] | None:
        return self.member_choices.pop(0)

    def confirm_group_action(self, parent: QWidget, title: str, text: str, accept_label: str) -> bool:
        return self.confirmations.pop(0)

    def attribute_form(
        self, parent: QWidget, title: str, name: str, description: str, value_type: AttributeType | None
    ) -> tuple[str, str, AttributeType] | None:
        return self.attribute_forms.pop(0)

    def edit_document_attributes(self, parent: QWidget, document_name: str, rows: Any) -> Any:
        return self.value_edits.pop(0)

    def confirm_attribute_action(self, parent: QWidget, title: str, text: str, accept_label: str) -> bool:
        return self.confirmations.pop(0)


def section_titles(modal: DocumentFilterDialog) -> list[str]:
    titles: list[str] = []
    for index in range(modal.tree.topLevelItemCount()):
        section = modal.tree.topLevelItem(index)
        assert section is not None
        titles.append(section.text(0))
    return titles


def press(modal: QWidget, label: str) -> None:
    for button in modal.findChildren(QAbstractButton):
        if button.text() == label:
            button.click()
            return
    raise AssertionError(f"button {label!r} not found")


def wait_until(app: QApplication, predicate: Callable[[], bool], timeout: float = 60.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("condition not reached in time")
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


class Run:
    """The whole acceptance run: the window, the scripted prompts, the world and the recorded checks."""

    def __init__(self, app: QApplication, scratch: Path, shots: Path | None) -> None:
        self.app = app
        self.shots = shots
        self.scratch = scratch
        (scratch / "fuentes").mkdir()
        self.project = scratch / "estudio.aspicio"
        self.world = build(self.project, scratch / "fuentes")
        self.main_project = self.project
        self.before_everything: dict[str, str] = {}
        self.ghost_project = scratch / "fantasma" / "estudio.aspicio"
        self.ghost_project.parent.mkdir()
        shutil.copy2(self.project, self.ghost_project)  # a copy of the closed project, for the reference-gone run
        self.prompts = Prompts(app, shots)
        self.prompts.path = self.project
        self.window = MainWindow(prompts=self.prompts)
        self.window.move(
            QGuiApplication.primaryScreen().availableGeometry().topLeft()
        )  # not on a smaller second monitor
        self.window.resize(1280, 720)
        self.window.show()
        app.processEvents()
        self.facts: dict[str, Any] = {"platform": app.platformName(), "scenarios": {}, "geometry": {}, "texts": {}}
        self.checks: dict[str, bool] = {}
        self.details: dict[str, str] = {}
        self.scenario = "setup"
        self.names = {doc: DOCUMENTS[i][0] for i, doc in enumerate(self.world.docs)}

    # --- recording ----------------------------------------------------------------------------------------------

    def check(self, name: str, ok: bool, detail: str = "") -> None:
        key = f"{self.scenario}: {name}"
        self.checks[key] = bool(ok)
        self.facts["scenarios"].setdefault(self.scenario, []).append(name)
        if not ok:
            self.details[key] = detail

    def geometry(self, tag: str) -> None:
        w = self.window
        self.facts["geometry"][tag] = [w.width(), w.height(), w.text_view.viewport().width()]

    def shot(self, name: str) -> None:
        if self.shots is not None:
            self.window.grab().save(str(self.shots / f"{name}.png"))

    # --- the window ---------------------------------------------------------------------------------------------

    def settle(self) -> None:
        wait_until(self.app, lambda: self.window.idle)

    def panel(self) -> dict[str, Any]:
        w = self.window
        return {
            "ids": [w.coded_quotations.item(r).data(ID_ROLE) for r in range(w.coded_quotations.count())],
            "texts": [w.coded_quotations.item(r).text() for r in range(w.coded_quotations.count())],
            "counts": w.coded_counts.text(),
            "summary": w.retrieval_filter_summary.text(),
            "state": w._retrieval_filter_state,
            "filter": w._retrieval_filter,
        }

    def select_code(self, key: str) -> None:
        assert self.window.codes.select_code(self.world.codes[key])
        self.settle()

    def include(self, on: bool) -> None:
        self.window.include_subcodes.setChecked(on)
        self.settle()

    def select_group(self, name: str) -> None:
        for row in range(self.window.groups.count()):
            if self.window.groups.item(row).data(ID_ROLE) == self.world.groups[name]:
                self.window.groups.setCurrentRow(row)
                return
        raise AssertionError("group not listed")

    def select_attribute(self, name: str) -> None:
        w = self.window
        for row in range(w.attributes.rowCount()):
            item = w.attributes.item(row, 0)
            if item is not None and item.data(ID_ROLE) == self.world.attributes[name]:
                w.attributes.setCurrentCell(row, 0)
                return
        raise AssertionError("attribute not listed")

    def select_document(self, index: int) -> None:
        w = self.window
        for row in range(w.documents.count()):
            if w.documents.item(row).data(ID_ROLE) == self.world.docs[index]:
                w.documents.setCurrentRow(row)
        self.settle()
        wait_until(self.app, lambda: w._doc_attrs is not None and w._doc_attrs.document_id == self.world.docs[index])

    # --- the real changes, through the window's own actions --------------------------------------------------------

    def rename_group(self, old: str, new: str) -> None:
        self.select_group(old)
        self.prompts.group_forms = [(new, "")]
        self.window.action_edit_group.trigger()
        self.settle()

    def set_members(self, name: str, *indices: int) -> None:
        self.select_group(name)
        self.prompts.member_choices = [frozenset(indices)]
        self.prompts.confirmations = [True]
        self.window.action_group_members.trigger()
        self.settle()

    def delete_group(self, name: str) -> None:
        self.select_group(name)
        self.prompts.confirmations = [True]
        self.window.action_delete_group.trigger()
        self.settle()

    def rename_attribute(self, old: str, new: str, kind: AttributeType) -> None:
        self.select_attribute(old)
        self.prompts.attribute_forms = [(new, "", kind)]
        self.window.action_edit_attribute.trigger()
        self.settle()

    def delete_attribute(self, name: str) -> None:
        self.select_attribute(name)
        self.prompts.confirmations = [True]
        self.window.action_delete_attribute.trigger()
        self.settle()

    def set_value(self, index: int, attribute: str, value: str | None) -> None:
        self.select_document(index)
        self.prompts.value_edits = [{self.world.attributes[attribute]: value}]
        self.window.action_edit_document_attributes.trigger()
        self.settle()

    # --- the real dialog ----------------------------------------------------------------------------------------

    def criteria(
        self,
        documents: tuple[int, ...] = (),
        groups: tuple[str, ...] = (),
        values: dict[str, tuple[str, ...]] | None = None,
        missing: tuple[str, ...] = (),
    ) -> RetrievalFilter:
        values = values or {}
        names = sorted(values.keys() | set(missing))
        return RetrievalFilter.of(
            [self.world.docs[i] for i in documents],
            DocumentFilter.of(
                [self.world.groups[g] for g in groups],
                [
                    AttributeCondition(self.world.attributes[a], frozenset(values.get(a, ())), a in missing)
                    for a in names
                ],
            ),
        )

    def dialog_step(
        self, wanted: RetrievalFilter | None, shot: str | None = None, apply: bool = True, inspect: Any = None
    ) -> Callable[[RetrievalFilterDialog], None]:
        """Check, in the real dialog, exactly the choices ``wanted`` describes (``None``: leave what is checked), then
        press **Aplicar** (or **Cancelar**)."""

        def step(modal: RetrievalFilterDialog) -> None:
            if inspect is not None:
                inspect(modal)
            if wanted is not None:
                modal.clear_all()
                for item, data in modal._choices():
                    on = False
                    if data[0] == "document":
                        on = data[1] in wanted.document_ids
                    elif data[0] == "group":
                        on = data[1] in wanted.documents.group_ids
                    elif data[0] == "value":
                        condition = wanted.documents.condition_for(AttributeId(data[1]))
                        on = condition is not None and data[2] in condition.values
                    elif data[0] == "missing":
                        condition = wanted.documents.condition_for(AttributeId(data[1]))
                        on = condition is not None and condition.include_missing
                    if on:
                        item.setCheckState(0, Qt.CheckState.Checked)
                assert modal.retrieval_filter() == wanted, "the dialog does not describe the wanted criteria"
            self.app.processEvents()
            if shot:
                self.prompts.shot(modal, shot)
            press(modal, messages.FILTER_APPLY if apply else messages.FILTER_CANCEL)

        return step

    def apply(self, wanted: RetrievalFilter, shot: str | None = None) -> None:
        self.prompts.retrieval_steps = [self.dialog_step(wanted, shot)]
        self.window.action_filter_retrieval.trigger()
        self.settle()
        wait_until(self.app, lambda: self.window._retrieval_filter_state != "pending")

    # --- expectations -------------------------------------------------------------------------------------------

    def expected(self, include: bool, code: str, criteria: RetrievalFilter) -> Expected:
        return oracle(
            self.project,
            self.world.codes[code],
            include,
            set(criteria.document_ids),
            set(criteria.documents.group_ids),
            {c.attribute_id: (set(c.values), c.include_missing) for c in criteria.documents.conditions},
        )

    def matches_oracle(self, label: str, code: str, include: bool, criteria: RetrievalFilter) -> Expected:
        """The panel shows exactly what the oracle says: ordered quotation ids, every count and the document scope."""
        w = self.window
        wanted = self.expected(include, code, criteria)
        shown = self.panel()
        self.check(
            f"{label}: quotations and their order equal the oracle",
            shown["ids"] == wanted.quotations,
            f"{shown['ids']} != {wanted.quotations}",
        )
        self.check(
            f"{label}: every count line equals the oracle",
            shown["counts"]
            == messages.filtered_retrieval_counts_text(
                messages.FilteredRetrievalCounts(
                    messages.RetrievalCounts(
                        total=len(wanted.quotations),
                        direct=wanted.direct,
                        subcode_only=len(wanted.quotations) - wanted.direct,
                        matching_codings=wanted.matching_codings,
                        include_subcodes=include,
                        codable=True,
                    ),
                    unfiltered_total=wanted.unfiltered_total,
                    documents_in_scope=len(wanted.in_scope),
                    documents_total=wanted.documents_total,
                )
            ),
            f"{shown['counts']!r}",
        )
        listed_docs = {w._coded[q].document_id for q in shown["ids"]}
        self.check(
            f"{label}: the documents of the listed quotations equal the oracle's",
            listed_docs == wanted.documents_with_results,
        )
        self.check(f"{label}: no listed quotation is outside the document scope", listed_docs <= set(wanted.in_scope))
        self.check(f"{label}: the filter is ready, not failed or pending", shown["state"] == "ready", shown["state"])
        return wanted

    def settled_filter(self) -> None:
        self.settle()
        wait_until(self.app, lambda: self.window._retrieval_filter_state != "pending")


def run_scenarios(run: Run, defect: str | None) -> None:
    w, p, world = run.window, run.prompts, run.world
    include = True
    E = "E"
    docs = world.docs

    # 1. open; the parent code with subcodes; the unfiltered retrieval
    run.scenario = "01 open and unfiltered retrieval"
    run.check("the platform is the native Windows one", run.app.platformName() == "windows", run.app.platformName())
    w.action_open.trigger()
    wait_until(run.app, lambda: w.documents.count() == 6 and w.idle)
    run.geometry("after open")
    run.select_code(E)
    run.include(True)
    run.check("the retrieval filter starts empty", w._retrieval_filter == EMPTY_RETRIEVAL_FILTER)
    unfiltered = run.panel()
    base = oracle(run.project, world.codes[E], True, set(), set(), {})
    run.check("unfiltered quotations equal the oracle", unfiltered["ids"] == base.quotations)
    run.check(
        "unfiltered counts keep the Stage 6b wording",
        unfiltered["counts"]
        == messages.retrieval_counts_text(
            messages.RetrievalCounts(
                total=len(base.quotations),
                direct=base.direct,
                subcode_only=len(base.quotations) - base.direct,
                matching_codings=base.matching_codings,
                include_subcodes=True,
                codable=True,
            )
        ),
        unfiltered["counts"],
    )
    run.check(
        "the summary is empty and 'Quitar filtros de citas' is disabled",
        unfiltered["summary"] == "" and not w.action_clear_retrieval_filter.isEnabled(),
    )
    run.check(
        "the filter button and its menu exist",
        [a.text() for a in (w.retrieval_filter_button.menu().actions())]
        == [messages.FILTER_QUOTATIONS, messages.CLEAR_QUOTATION_FILTERS, messages.RETRIEVAL_DETAILS],
    )
    run.shot("01-opened-unfiltered")
    before_everything = project_dump(run.project)
    run.before_everything = before_everything

    # 2. the dialog: cancel changes nothing
    run.scenario = "02 open the real dialog and cancel"
    seen: dict[str, Any] = {}

    def inspect_empty(modal: RetrievalFilterDialog) -> None:
        seen["labels"] = modal.labels()
        seen["size"] = [
            modal.width(),
            modal.height(),
            modal.minimumSizeHint().width(),
            modal.minimumSizeHint().height(),
        ]
        seen["sections"] = section_titles(modal)
        seen["current"] = modal.retrieval_filter()

    mark = len(w.request_log)
    p.retrieval_steps = [run.dialog_step(None, "02-dialog-empty", apply=False, inspect=inspect_empty)]
    w.action_filter_retrieval.trigger()
    run.settle()
    run.check(
        "the dialog is the real RetrievalFilterDialog (it listed documents, groups and attributes)",
        seen["sections"][0] == "Documentos" and messages.FILTER_GROUPS_SECTION in seen["sections"],
        str(seen["sections"]),
    )
    run.check(
        "every document, group and attribute value is offered",
        all(DOCUMENTS[i][0] in " ".join(seen["labels"]) for i in range(6))
        and any(label.startswith("Norte (4)") for label in seen["labels"])
        and any(label.startswith(messages.NO_VALUE_CHECK) for label in seen["labels"]),
    )
    run.check("it opened with nothing checked", seen["current"] == EMPTY_RETRIEVAL_FILTER)
    run.check("cancel leaves the criteria empty", w._retrieval_filter == EMPTY_RETRIEVAL_FILTER)
    run.check("cancel leaves the panel exactly as it was", run.panel() == unfiltered)
    asked = [n for _i, n, s in w.request_log[mark:] if s == "queued"]
    run.check(
        "cancel asked for the options and for no retrieval of any kind",
        "LoadRetrievalFilterOptions" in asked and not any("Retrieval" in n and "Options" not in n for n in asked),
        str(asked),
    )
    run.facts["geometry"]["retrieval_dialog"] = seen["size"]

    # 3. documents one by one, then groups and typed conditions
    run.scenario = "03 combined criteria"
    docs_only = run.criteria(documents=(0, 1, 2, 3))
    run.apply(docs_only, "03-dialog-documents-selected")
    run.matches_oracle("documents only", E, include, docs_only)
    run.check(
        "the summary names the first selected document and counts the rest",
        w.retrieval_filter_summary.text() == "Filtro activo: documento \u00abEntrevista 01\u00bb (+3)",
        w.retrieval_filter_summary.text(),
    )
    run.shot("03-documents-only-active")
    typed = {"Sector": (EDUCACION, "Salud"), "Activo": ("true",)}
    groups_only = run.criteria(groups=("Sur", "Oeste"))
    attributes_only = run.criteria(values=typed)
    combined = run.criteria(documents=(0, 1, 2, 3), groups=("Sur", "Oeste"), values=typed)
    p.retrieval_steps = [run.dialog_step(None, "04-dialog-adding-groups-and-attributes", apply=False)]
    w.action_filter_retrieval.trigger()  # the dialog shows the documents already chosen
    run.settle()
    run.check("the dialog reopens with the applied documents checked", w._retrieval_filter == docs_only)
    run.apply(combined, "05-dialog-combined")
    got = run.matches_oracle("documents + groups + typed conditions", E, include, combined)
    run.check(
        "the combination is a strict subset of each part",
        0 < len(got.quotations) < len(run.expected(include, E, docs_only).quotations),
    )
    for label, part in (("documents", docs_only), ("groups", groups_only), ("typed conditions", attributes_only)):
        run.check(
            f"the {label} alone give strictly more quotations than the combination",
            len(run.expected(include, E, part).quotations) > len(got.quotations),
        )
    run.check(
        "the summary preview accounts for every selected criterion",
        w.retrieval_filter_summary.text() == "Filtro activo: documento \u00abEntrevista 01\u00bb (+7)",
        w.retrieval_filter_summary.text(),
    )
    run.check(
        "a boolean and a text value are exact conditions",
        {c.attribute_id for c in w._retrieval_filter.documents.conditions}
        == {world.attributes["Sector"], world.attributes["Activo"]},
    )
    run.shot("06-combined-filter-active")
    run.geometry("combined filter")
    combined_panel = run.panel()
    combined_expected = got

    # 4. a legitimate zero result
    run.scenario = "04 zero result"
    empty_group = run.criteria(groups=("Vac\u00edo",))
    run.apply(empty_group, "07-dialog-empty-group")
    zero = run.matches_oracle("empty group", E, include, empty_group)
    run.check("there are no quotations and the list is empty", zero.quotations == [] and run.panel()["ids"] == [])
    run.check(
        "'Ninguna cita cumple el filtro.' is shown and is not an error",
        run.panel()["counts"].startswith(messages.RETRIEVAL_FILTER_NO_MATCH) and w.banner_kind != "error",
    )
    run.shot("08-zero-result")

    run.check(
        "scenarios 2 to 4 (cancel, documents, groups, typed conditions, zero result) wrote nothing to the project",
        project_dump(run.project) == before_everything,
    )

    # 5. a selected value nobody holds any more stays selected (count 0)
    run.scenario = "05 selected value with count zero"
    ten = run.criteria(values={"Cifra": ("10",)})
    run.apply(ten, "09-dialog-number-selected")
    held_by_two = run.matches_oracle("Cifra = 10", E, include, ten)
    run.check(
        "two documents hold the value, so there are results",
        len(held_by_two.in_scope) == 2 and held_by_two.quotations != [],
    )
    run.set_value(1, "Cifra", None)
    run.set_value(2, "Cifra", None)
    run.settled_filter()
    run.check(
        "nobody holds the value any more (stored)",
        query(
            run.project,
            "SELECT count(*) FROM document_attribute_value WHERE attribute_id = ?",
            (world.attributes["Cifra"],),
        )[0][0]
        == 1,
    )
    run.check("the selection is kept, not pruned and not broadened", w._retrieval_filter == ten)
    zero_value = run.matches_oracle("vanished value", E, include, ten)
    run.check(
        "the result is a valid zero",
        zero_value.quotations == [] and run.panel()["counts"].startswith(messages.RETRIEVAL_FILTER_NO_MATCH),
    )
    run.check("no removal is announced", "Se quit" not in w.banner.text())
    labels5: dict[str, Any] = {}

    def inspect_zero(modal: RetrievalFilterDialog) -> None:
        labels5["checked"] = [
            item.text(0) for item, data in modal._choices() if item.checkState(0) == Qt.CheckState.Checked
        ]
        labels5["all"] = modal.labels()

    p.retrieval_steps = [run.dialog_step(None, "10-dialog-zero-count-value", apply=False, inspect=inspect_zero)]
    w.action_filter_retrieval.trigger()
    run.settle()
    run.check(
        "the dialog offers the vanished value with count 0, checked",
        "10 (0)" in labels5["checked"],
        str(labels5["checked"]),
    )
    run.shot("11-zero-count-value-active")

    after_values = project_dump(run.project)  # after the value edits of scenario 5: filtering adds nothing below
    # 6. clear: the original unfiltered retrieval; reapply
    run.scenario = "06 clear and reapply"
    w.action_clear_retrieval_filter.trigger()
    run.settle()
    cleared = run.panel()
    run.check("the criteria are empty", w._retrieval_filter == EMPTY_RETRIEVAL_FILTER)
    run.check(
        "the unfiltered retrieval is exactly the original (ids, rows, counts)",
        cleared["ids"] == unfiltered["ids"]
        and cleared["texts"] == unfiltered["texts"]
        and cleared["counts"] == unfiltered["counts"],
    )
    run.check(
        "the summary is empty and the clear action disabled",
        cleared["summary"] == "" and not w.action_clear_retrieval_filter.isEnabled(),
    )
    run.shot("12-cleared")
    run.apply(combined, "13-dialog-reapply")
    run.matches_oracle("reapplied", E, include, combined)
    run.check("the reapplied results equal the first combined results", run.panel()["ids"] == combined_panel["ids"])
    run.check(
        "filtering (apply, clear, reapply) wrote nothing to the project", project_dump(run.project) == after_values
    )

    # 7. membership and value changes
    run.scenario = "07 membership and value changes"
    run.set_members("Sur", 2, 4)  # document 3 leaves Sur
    w_state = run.matches_oracle("after Sur lost a member", E, include, combined)
    run.check("the criteria are unchanged by a membership change", w._retrieval_filter == combined)
    run.check(
        "the membership change shows in the results",
        run.panel()["ids"] != combined_panel["ids"] or combined_expected.quotations == w_state.quotations,
    )
    run.shot("14-after-membership-change")
    run.set_value(2, "Sector", None)  # document 2 loses its sector: it leaves the scope
    cleared_value = run.matches_oracle("after a value was cleared", E, include, combined)
    run.check("clearing the value changed the results", cleared_value.quotations != w_state.quotations)
    run.set_value(2, "Sector", EDUCACION)
    run.matches_oracle("after a value was set", E, include, combined)
    run.set_value(1, "Activo", "true")  # document 1 now satisfies every condition: the scope grows
    grown = run.matches_oracle("after a value made another document pass", E, include, combined)
    run.check("setting the value made new quotations appear", len(grown.quotations) > len(w_state.quotations))
    run.set_value(1, "Activo", "false")
    run.check(
        "the criteria still equal the applied ones",
        w._retrieval_filter == combined and w.banner_kind in ("info", "none"),
    )
    run.check("a successful change did not leave the panel pending or failed", w._retrieval_filter_state == "ready")
    run.set_members("Sur", 2, 3, 4)  # restored
    run.matches_oracle("restored", E, include, combined)
    run.check("the restored state gives the first combined results again", run.panel()["ids"] == combined_panel["ids"])

    # 8. renames keep the stable selection
    run.scenario = "08 renames"
    before = run.panel()
    run.rename_group("Sur", "Sur Central")
    run.check("the group rename keeps the selection (ids, not names)", w._retrieval_filter == combined)
    run.check(
        "the group rename changes no result and announces no removal",
        run.panel()["ids"] == before["ids"] and "Se quit" not in w.banner.text(),
    )
    run.rename_attribute("Sector", "Sector econ\u00f3mico", AttributeType.TEXT)
    run.check("the attribute rename keeps the selection", w._retrieval_filter == combined)
    run.matches_oracle("after both renames", E, include, combined)
    renamed: dict[str, Any] = {}

    def inspect_renamed(modal: RetrievalFilterDialog) -> None:
        renamed["checked"] = [
            item.text(0) for item, data in modal._choices() if item.checkState(0) == Qt.CheckState.Checked
        ]
        renamed["labels"] = modal.labels()

    p.retrieval_steps = [run.dialog_step(None, "15-dialog-after-renames", apply=False, inspect=inspect_renamed)]
    w.action_filter_retrieval.trigger()
    run.settle()
    run.check(
        "the dialog shows the new names, still checked",
        any(label.startswith("Sur Central") for label in renamed["checked"])
        and any(label.startswith("Sector econ") or label.startswith(EDUCACION) for label in renamed["checked"]),
        str(renamed["checked"]),
    )
    run.check("the dialog lists the new names", any(label.startswith("Sur Central") for label in renamed["labels"]))
    run.shot("16-after-renames")

    # 9. deletions: explicit reconciliation
    run.scenario = "09 deletions"
    run.delete_group("Sur")  # selected by its stable id: the name changed in scenario 8
    after_group = RetrievalFilter.of(
        [docs[i] for i in (0, 1, 2, 3)],
        DocumentFilter.of([world.groups["Oeste"]], list(combined.documents.conditions)),
    )
    run.check("deleting the group removes only that group from the criteria", w._retrieval_filter == after_group)
    run.check(
        "the banner says which group went and that the list was updated",
        "Sur Central" in w.banner.text() and "Se quit" in w.banner.text() and "Se actualiz" in w.banner.text(),
        w.banner.text(),
    )
    run.matches_oracle("after the group was deleted", E, include, after_group)
    run.check(
        "the summary follows",
        w.retrieval_filter_summary.text() == "Filtro activo: documento \u00abEntrevista 01\u00bb (+6)",
        w.retrieval_filter_summary.text(),
    )
    run.shot("17-after-group-deleted")
    run.delete_attribute("Activo")
    after_attribute = RetrievalFilter.of(
        [docs[i] for i in (0, 1, 2, 3)],
        DocumentFilter.of(
            [world.groups["Oeste"]],
            [c for c in combined.documents.conditions if c.attribute_id == world.attributes["Sector"]],
        ),
    )
    run.check(
        "deleting the attribute removes its condition and keeps the others", w._retrieval_filter == after_attribute
    )
    run.check(
        "the banner names the attribute",
        "Activo" in w.banner.text() and "el atributo" in w.banner.text(),
        w.banner.text(),
    )
    run.matches_oracle("after the attribute was deleted", E, include, after_attribute)
    run.shot("18-after-attribute-deleted")
    late = w._retrieval_filter  # what is left of the combination: the documents, the group Oeste and Sector
    run.check("what is left is the documents, one group and one typed condition", late == after_attribute)
    only_ids = RetrievalFilter.of([docs[0]])
    run.apply(only_ids, "19-dialog-one-document")
    run.matches_oracle("one document", E, include, only_ids)
    after_navigator_base = run.panel()

    # 10. navigator independence and navigation to a hidden document
    run.scenario = "10 navigator independence and navigation"
    navigator_choice = {"Oeste": world.groups["Oeste"]}

    def navigator_step(modal: DocumentFilterDialog) -> None:
        for item, data in modal._choices():
            if data[0] == "group" and data[1] == navigator_choice["Oeste"]:
                item.setCheckState(0, Qt.CheckState.Checked)
        run.app.processEvents()
        p.shot(modal, "20-navigator-dialog")
        press(modal, messages.FILTER_APPLY)

    retrieval_before = w._retrieval_filter
    run.select_document(1)  # open a document that the navigator filter will keep, so document 0 is hidden
    p.navigator_steps = [navigator_step]
    w.action_filter_documents.trigger()
    run.settle()
    wait_until(run.app, lambda: w._filter_state == "ready")

    def matching_rows() -> list[str]:
        """The rows that really match (the open document outside the filter is shown, marked, but is not one)."""
        rows = [w.documents.item(r).text() for r in range(w.documents.count()) if not w.documents.isRowHidden(r)]
        return [t for t in rows if not t.endswith(messages.OUTSIDE_FILTER)]

    visible = matching_rows()
    run.check(
        "the navigator filter hides the documents outside Oeste",
        len(visible) == 3 and not any(run.names[docs[0]] in t for t in visible),
        str(visible),
    )
    run.check(
        "the retrieval criteria were not touched by the navigator filter", w._retrieval_filter == retrieval_before
    )
    run.check("the retrieval results were not touched either", run.panel() == after_navigator_base)
    run.check(
        "the navigator filter is not the retrieval filter",
        w._filter.group_ids == frozenset({world.groups["Oeste"]}) and w._filter != w._retrieval_filter.documents,
    )
    hidden_row = next(r for r in range(w.documents.count()) if w.documents.item(r).data(ID_ROLE) == docs[0])
    run.check(
        "the document of the first listed quotation is hidden by the navigator", w.documents.isRowHidden(hidden_row)
    )
    w.coded_quotations.setCurrentRow(0)
    first_quotation = str(w.coded_quotations.item(0).data(ID_ROLE))
    stored = query(run.project, "SELECT document_id, start_cp, end_cp FROM quotation WHERE id = ?", (first_quotation,))[
        0
    ]
    w.go_to_coded_quotation()
    wait_until(run.app, lambda: w.idle and w._binding is not None and w._binding.document_id == stored[0])
    wait_until(run.app, lambda: w._selected_id(w.document_quotations) == first_quotation)
    run.check(
        "the quotation of the hidden document is reached and selected in its own document",
        w._binding is not None and w._binding.document_id == stored[0],
    )
    run.check(
        "the opened document is shown marked as outside the navigator filter",
        w.documents.item(hidden_row).text().endswith(messages.OUTSIDE_FILTER),
        w.documents.item(hidden_row).text(),
    )
    run.check(
        "the stored range was not changed by navigating",
        query(run.project, "SELECT start_cp, end_cp FROM quotation WHERE id = ?", (first_quotation,))[0]
        == (stored[1], stored[2]),
    )
    run.check("navigation left the retrieval panel and criteria as they were", run.panel() == after_navigator_base)
    run.check("navigation raised no refusal", w.banner_kind != "refusal", w.banner.text())
    run.shot("21-navigated-to-a-document-the-navigator-hides")
    w.action_clear_filter.trigger()
    run.settle()
    run.check(
        "clearing the navigator filter leaves the retrieval filter alone",
        w._retrieval_filter == retrieval_before and run.panel() == after_navigator_base,
    )
    run.apply(late, "22-dialog-restore-late")
    first_filtered = run.panel()
    p.navigator_steps = [navigator_step]
    w.action_filter_documents.trigger()
    run.settle()
    wait_until(run.app, lambda: w._filter_state == "ready")
    run.check(
        "a retrieval apply after a navigator filter does not change the navigator's rows",
        matching_rows() == visible,
    )
    w.action_clear_filter.trigger()
    run.settle()
    run.check("the filtered results survive the navigator round trip", run.panel() == first_filtered)

    # 11. a pending-request transition with replies held in the worst order
    run.scenario = "11 pending transition and stale replies"
    other = run.criteria(groups=("Oeste",))
    plan = [(other, "24-held-dialog-a"), (late, "26-held-dialog-b"), (other, "26-held-dialog-c")]  # A, B, A again
    with Held(w) as held:
        for index, (criteria, shot) in enumerate(plan):
            p.retrieval_steps = [run.dialog_step(criteria, shot, apply=True)]
            w.action_filter_retrieval.trigger()
            held.wait("LoadRetrievalFilterOptions", index + 1)
            w._on_reply(held.of("LoadRetrievalFilterOptions")[index])  # opens the real dialog; the timer applies it
            held.wait("LoadFilteredCodeRetrieval", index + 1)
            if index == 0:
                run.check(
                    "while the answer is on its way the panel is empty and the summary says so",
                    run.panel()["ids"] == []
                    and w.retrieval_filter_summary.text() == messages.RETRIEVAL_FILTER_UPDATING,
                    w.retrieval_filter_summary.text(),
                )
                run.check("the pending criteria are those just applied", w._retrieval_filter == other)
                run.shot("25-pending-state")
        first, second, third = held.of("LoadFilteredCodeRetrieval")
        w._on_reply(third)  # the newest reply first ...
        newest_panel = run.panel()
        w._on_reply(first)  # ... then the oldest (the same criteria as the newest) ...
        after_first = run.panel()
        w._on_reply(second)  # ... and the one in the middle (other criteria)
        after_second = run.panel()
    run.settle()
    wanted_other = run.expected(include, E, other)
    run.check(
        "the newest reply is shown", newest_panel["ids"] == wanted_other.quotations and newest_panel["state"] == "ready"
    )
    run.check("an older reply for the very same criteria changes nothing", after_first == newest_panel)
    run.check("an older reply for other criteria changes nothing", after_second == newest_panel)
    discarded = {i for i, n, s in w.request_log if n == "LoadFilteredCodeRetrieval" and s == "discarded"}
    run.check(
        "both stale replies are logged as discarded",
        {first.request_id, second.request_id} <= discarded,
        str(discarded),
    )
    run.check("the criteria are those of the newest request", w._retrieval_filter == other)
    run.apply(late, "27-restore-late")
    run.matches_oracle("restored after the stale replies", E, include, late)
    # two successful changes with their option reads on the way: the older options reply must not be applied
    with Held(w) as held:
        for name in ("Occidente", "Poniente"):
            run.select_group("Oeste")
            p.group_forms = [(name, "")]
            w.action_edit_group.trigger()
            wait_until(run.app, lambda: bool(held.of("EditGroup")))
            w._on_reply(held.of("EditGroup")[-1])  # the change succeeds: the options are asked for again
            wait_until(run.app, lambda: bool(held.of("LoadGroups")))
            w._on_reply(held.of("LoadGroups")[-1])
            held.replies[:] = [r for r in held.replies if type(r.request).__name__ not in ("EditGroup", "LoadGroups")]
        options = held.of("LoadRetrievalFilterOptions")
        run.check("each successful change asked for the options again", len(options) >= 2, str(len(options)))
        mark = len(w.request_log)
        w._on_reply(options[-2])  # the older options reply first
        asked = [n for _i, n, s in w.request_log[mark:] if s == "queued"]
        run.check("the older options reply asks for nothing", asked == [], str(asked))
        run.check(
            "the older options reply is logged as discarded",
            (options[-2].request_id, "LoadRetrievalFilterOptions", "discarded") in w.request_log,
        )
        run.check(
            "the panel is still held back while the newest options are awaited", w._retrieval_filter_state == "pending"
        )
        w._on_reply(options[-1])  # the newest
        wait_until(run.app, lambda: len(held.of("LoadFilteredCodeRetrieval")) >= 1)
        w._on_reply(held.of("LoadFilteredCodeRetrieval")[-1])
    run.settle()
    run.check(
        "exactly one retrieval followed the newest options",
        len([1 for _i, n, s in w.request_log[mark:] if n == "LoadFilteredCodeRetrieval" and s == "queued"]) == 1,
    )
    run.check("the criteria kept the renamed group (an id)", w._retrieval_filter == late)
    run.matches_oracle("after the two renames with held options", E, include, late)
    # a stale error after a newer success
    with Held(w) as held:
        w.include_subcodes.setChecked(False)
        w.include_subcodes.setChecked(True)
        wait_until(run.app, lambda: len(held.of("LoadFilteredCodeRetrieval")) == 2)
        old, new = held.of("LoadFilteredCodeRetrieval")
        w._on_reply(new)
        good = run.panel()
        stale_error = Reply(
            old.request_id,
            old.request,
            None,
            ErrorInfo("refusal", str(ErrorCode.REFERENCE_NOT_FOUND), "synthetic", None),
        )
        w._on_reply(stale_error)
        after_error = run.panel()
    run.settle()
    run.check(
        "a stale error after a newer success is discarded",
        after_error == good and good["state"] == "ready" and w.banner_kind != "error",
    )

    # 12. failures
    run.scenario = "12 failures never fall back to unfiltered quotations"
    import aspicioqda.ui.worker as worker_module  # the worker looks these names up at call time (a run-time seam)

    real_retrieve = vars(worker_module)["retrieve_filtered"]
    real_options = vars(worker_module)["retrieval_filter_options"]

    def broken_retrieve(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("synthetic failure")

    def broken_options(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("synthetic failure")

    mark = len(w.request_log)
    vars(worker_module)["retrieve_filtered"] = broken_retrieve
    try:
        run.include(False)  # a new filtered retrieval is asked for and fails
        run.settle()
        failed_panel = run.panel()
        asked = [n for _i, n, s in w.request_log[mark:] if s == "queued"]
    finally:
        vars(worker_module)["retrieve_filtered"] = real_retrieve
    run.check(
        "a failed filtered retrieval clears every quotation and count",
        failed_panel["ids"] == [] and failed_panel["counts"] == "",
    )
    run.check(
        "the filter stays active and shows 'error', not another state",
        failed_panel["state"] == "failed"
        and failed_panel["summary"] == messages.RETRIEVAL_FILTER_FAILED_SHORT
        and failed_panel["filter"] == late,
    )
    run.check(
        "the banner says nothing unfiltered is shown instead",
        w.banner_kind == "error" and w.banner.text().endswith(messages.RETRIEVAL_FILTER_FAILED),
        w.banner.text(),
    )
    run.check("no unfiltered retrieval was asked for instead", "LoadCodeRetrieval" not in asked, str(asked))
    run.shot("27-failed-filtered-retrieval")
    run.include(True)  # the next request asks again, and works
    run.matches_oracle("recovered after the failure", E, include, late)
    # a failed options read prunes nothing
    vars(worker_module)["retrieval_filter_options"] = broken_options
    mark = len(w.request_log)
    try:
        run.delete_group("Oeste")
        run.settle()
        failed_options = run.panel()
        asked = [n for _i, n, s in w.request_log[mark:] if s == "queued"]
    finally:
        vars(worker_module)["retrieval_filter_options"] = real_options
    run.check(
        "the group is really deleted",
        query(run.project, "SELECT count(*) FROM document_group WHERE id = ?", (world.groups["Oeste"],))[0][0] == 0,
    )
    run.check(
        "a failed options read prunes nothing (the deleted group is still in the criteria)",
        world.groups["Oeste"] in w._retrieval_filter.documents.group_ids,
    )
    run.check(
        "the filter is shown as failed and the list stays empty",
        failed_options["state"] == "failed" and failed_options["ids"] == [],
    )
    run.check(
        "neither retrieval was asked for while the options are unknown",
        not {"LoadCodeRetrieval", "LoadFilteredCodeRetrieval"} & set(asked),
        str(asked),
    )
    run.check(
        "the banner says the refresh did not happen",
        "No se pudo actualizar el filtro de citas" in w.banner.text(),
        w.banner.text(),
    )
    # the next successful options read reconciles first, explicitly
    p.retrieval_steps = [run.dialog_step(None, "28-dialog-after-reconcile", apply=False)]
    w.action_filter_retrieval.trigger()
    run.settle()
    run.check(
        "the next successful options read removes the deleted group, explicitly",
        world.groups["Oeste"] not in w._retrieval_filter.documents.group_ids
        and "Poniente" in w.banner.text()  # its name since scenario 11
        and "Se quit" in w.banner.text(),
        w.banner.text(),
    )
    reconciled = w._retrieval_filter
    run.matches_oracle("after reconciliation", E, include, reconciled)
    # the project closes while a filtered reply is on its way
    with Held(w) as held:
        w.include_subcodes.setChecked(False)
        wait_until(run.app, lambda: len(held.of("LoadFilteredCodeRetrieval")) == 1)
        w.close_project()
        wait_until(run.app, lambda: len(held.of("CloseProject")) == 1)
        w._on_reply(held.of("CloseProject")[0])
        w._on_reply(held.of("LoadFilteredCodeRetrieval")[0])  # the reply of the closed project arrives afterwards
    run.settle()
    run.check(
        "a reply that arrives after the project closed changes nothing",
        w.coded_quotations.count() == 0 and w.coded_counts.text() == "" and not w._project_open,
    )

    # 13. close and reopen
    run.scenario = "13 close and reopen"
    run.check(
        "closing the project cleared the criteria and the summary",
        w._retrieval_filter == EMPTY_RETRIEVAL_FILTER
        and w.retrieval_filter_summary.text() == ""
        and not w.action_clear_retrieval_filter.isEnabled(),
    )
    p.path = run.project
    w.action_open.trigger()
    wait_until(run.app, lambda: w.documents.count() == 6 and w.idle)
    run.check("reopened: the retrieval filter is empty", w._retrieval_filter == EMPTY_RETRIEVAL_FILTER)
    run.select_code(E)
    run.include(True)
    reopened = run.panel()
    base_now = oracle(run.project, world.codes[E], True, set(), set(), {})
    run.check(
        "reopened: the unfiltered retrieval equals the oracle",
        reopened["ids"] == base_now.quotations and reopened["summary"] == "",
    )
    run.check("reopened: nothing of the old session is shown", w.banner_kind != "error")
    run.shot("29-reopened")


def run_compact(run: Run) -> None:
    """Stage A9.2e on the native platform (the real font and the real 274 px column): the counts and the heading are
    one line each while a filter is active, nothing is lost for assistive technology, the unfiltered panel is as it
    was, and the list never has less height than before the filter. The state found is the state left."""
    w = run.window
    run.scenario = "16 compact presentation of the retrieval panel (A9.2e)"
    run.select_code("E")
    run.include(True)
    label = w.coded_counts
    row = w.retrieval_filter_summary.parentWidget()
    assert row is not None and row.layout() is not None
    title = row.layout().itemAt(0).widget()  # type: ignore[union-attr]
    summary = w.retrieval_filter_summary
    unfiltered_text = label.text()
    unfiltered_list = w.coded_quotations.height()
    run.check(
        "unfiltered: the counts are the Stage 6b wrapped text, nothing abridged, no separate description",
        label.wordWrap() and label.shown_text() == unfiltered_text and label.toolTip() == "" and unfiltered_text != "",
    )
    run.check(
        "the title is never elided at the real column width",
        title.shown_text() == title.text() == "Citas codificadas",  # type: ignore[union-attr]
        title.shown_text(),  # type: ignore[union-attr]
    )
    criteria = run.criteria(groups=("Norte",))  # the group Sur and the attribute Sector were deleted by scenario 9
    run.apply(criteria)
    wanted = run.matches_oracle("compact filtered", "E", True, criteria)
    abridged = messages.filtered_retrieval_counts_abridged(
        messages.FilteredRetrievalCounts(
            messages.RetrievalCounts(
                total=len(wanted.quotations),
                direct=wanted.direct,
                subcode_only=len(wanted.quotations) - wanted.direct,
                matching_codings=wanted.matching_codings,
                include_subcodes=True,
                codable=True,
            ),
            unfiltered_total=wanted.unfiltered_total,
            documents_in_scope=len(wanted.in_scope),
            documents_total=wanted.documents_total,
        )
    )
    run.check(
        "filtered: the counts are one line of constant height",
        not label.wordWrap() and label.height() == label.sizeHint().height() == label.minimumSizeHint().height(),
        str(label.height()),
    )
    run.check(
        "filtered: what is painted is the oracle's abridged figures, complete at the real width",
        label.shown_text() == abridged and "\u2026" not in label.shown_text(),
        label.shown_text(),
    )
    run.check(
        "filtered: the whole detail is the text, the tooltip and the accessible name",
        label.text() == label.toolTip() == label.accessibleName() and "Documentos en el filtro" in label.text(),
    )
    run.check(
        "filtered: the heading's state word is painted whole; the accessible description holds the criteria",
        summary.shown_text() == messages.RETRIEVAL_FILTER_ACTIVE_SHORT
        and summary.text().startswith("Filtro activo: ")
        and summary.accessibleName() == "Filtro de citas activo: 1 grupo"
        and summary.accessibleDescription() == summary.toolTip().strip() != "",
        summary.shown_text(),
    )
    run.check(
        "filtered: the list has at least the height it had without the filter",
        w.coded_quotations.height() >= unfiltered_list,
        f"{w.coded_quotations.height()} < {unfiltered_list}",
    )
    run.facts["geometry"]["a92e filtered"] = {
        "counts_height": label.height(),
        "list_height": w.coded_quotations.height(),
        "unfiltered_list_height": unfiltered_list,
        "painted_counts": label.shown_text(),
        "painted_summary": summary.shown_text(),
    }
    run.shot("34-compact-filtered")
    run.apply(run.criteria(groups=("Vac\u00edo",)))
    run.check(
        "no results: the painted counts say so first and the state is ready, not failed",
        label.shown_text().startswith("Ninguna cita cumple el filtro") and w._retrieval_filter_state == "ready",
        label.shown_text(),
    )
    import aspicioqda.ui.worker as worker_module  # the worker looks this name up at call time (a run-time seam)

    real_retrieve = vars(worker_module)["retrieve_filtered"]

    def broken_retrieve(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("synthetic failure")

    vars(worker_module)["retrieve_filtered"] = broken_retrieve
    try:
        run.include(False)
        run.settle()
    finally:
        vars(worker_module)["retrieve_filtered"] = real_retrieve
    run.check(
        "failed: the heading says so whole, the counts are empty, the list is empty, never the unfiltered results",
        w._retrieval_filter_state == "failed"
        and summary.shown_text() == messages.RETRIEVAL_FILTER_FAILED_BRIEF
        and label.text() == ""
        and label.shown_text() == ""
        and w.coded_quotations.count() == 0,
        summary.shown_text(),
    )
    run.shot("35-compact-failed")
    run.include(True)
    w.action_clear_retrieval_filter.trigger()
    run.settle()
    run.check(
        "cleared: the wrapped unfiltered counts are back, exactly as before the filter",
        w._retrieval_filter == EMPTY_RETRIEVAL_FILTER
        and label.wordWrap()
        and label.text() == unfiltered_text
        and label.toolTip() == ""
        and summary.shown_text() == "",
    )


def run_details(run: Run) -> None:
    """Stage A9.2f on the native platform: a keyboard-only person reads the whole retrieval information. The details
    open from the keyboard Menu key on the list and from the Filtros button; they say what the oracle says, in a window
    the keyboard can read and close; asking for them requests nothing and moves nothing. The state found is the state
    left (unfiltered)."""
    w, app, prompts = run.window, run.app, run.prompts
    run.scenario = "17 keyboard-only retrieval details (A9.2f)"
    run.select_code("E")
    run.include(True)
    criteria = run.criteria(groups=("Norte",))
    run.apply(criteria)
    wanted = run.matches_oracle("details: the filtered panel", "E", True, criteria)
    counts_full = messages.filtered_retrieval_counts_text(
        messages.FilteredRetrievalCounts(
            messages.RetrievalCounts(
                total=len(wanted.quotations),
                direct=wanted.direct,
                subcode_only=len(wanted.quotations) - wanted.direct,
                matching_codings=wanted.matching_codings,
                include_subcodes=True,
                codable=True,
            ),
            unfiltered_total=wanted.unfiltered_total,
            documents_in_scope=len(wanted.in_scope),
            documents_total=wanted.documents_total,
        )
    )
    summary_full = messages.retrieval_filter_summary_tooltip("ready", 0, 1, 0)
    expected_text = messages.retrieval_details_text(
        summary=summary_full,
        criteria=[f"Grupos: \u00abNorte\u00bb (id {run.world.groups['Norte']})"],
        outcome="counts",
        counts=counts_full,
    )
    label, summary = w.coded_counts, w.retrieval_filter_summary
    run.check(
        "what is painted is abridged, so only the details give the whole text without a tooltip",
        label.shown_text() != counts_full and summary.shown_text() != summary_full,
        f"{label.shown_text()!r} / {summary.shown_text()!r}",
    )

    def measure() -> dict[str, Any]:
        heading = summary.parentWidget()
        assert heading is not None
        hint = w.minimumSizeHint()
        return {
            "window": (w.width(), w.height()),
            "viewport": w.text_view.viewport().width(),
            "list": w.coded_quotations.height(),
            "counts": (label.height(), label.shown_text()),
            "summary": summary.shown_text(),
            "heading": (heading.width(), heading.height()),
            "button": (w.retrieval_filter_button.width(), w.retrieval_filter_button.height()),
            "min_hint": (hint.width(), hint.height()),
        }

    def reader(seen: dict[str, Any], shot: str | None = None, press_tab: bool = True) -> Callable[[Any], None]:
        def step(modal: Any) -> None:
            seen["is_details_window"] = isinstance(modal, _RetrievalDetailsDialog)
            seen["text"] = modal.text.toPlainText()
            focus = QApplication.focusWidget()
            seen["focus_on_text"] = focus is modal.text
            seen["read_only"] = modal.text.isReadOnly()
            seen["title"] = modal.windowTitle()
            if shot:
                prompts.shot(modal, shot)
            if press_tab and focus is not None:
                QTest.keyClick(focus, Qt.Key.Key_Tab)
                second = QApplication.focusWidget()
                seen["tab_to"] = second.text() if isinstance(second, QPushButton) else None
                focus = second
            assert focus is not None
            QTest.keyClick(focus, Qt.Key.Key_Escape)  # a button ignores Escape: the details window takes it

        return step

    def drive_menu(*keys: Qt.Key) -> dict[str, Any]:
        report: dict[str, Any] = {}

        def press() -> None:
            popup = QApplication.activePopupWidget()
            if not isinstance(popup, QMenu):
                report["opened"] = False
                return
            report["opened"] = True
            report["enabled"] = [a.text() for a in popup.actions() if a.isEnabled()]
            report["enabled_actions"] = [a for a in popup.actions() if a.isEnabled()]
            for key in keys:
                QTest.keyClick(popup, key)

        QTimer.singleShot(300, press)
        return report

    def shown(report: dict[str, Any]) -> str:
        return str({k: v for k, v in report.items() if k != "enabled_actions"})

    def back_to(widget: QWidget) -> bool:
        wait_until(app, lambda: QApplication.activeWindow() is w)
        return QApplication.focusWidget() is widget and QApplication.activeModalWidget() is None

    quiet = (list(w.request_log), w._retrieval_seq, w._retrieval_options_seq)
    before = measure()
    # The list's menu (since A9.3c2b2): Ver contexto, Filtrar, Quitar, Detalles; the Filtros menu has the last three.
    list_keys = (Qt.Key.Key_Down, Qt.Key.Key_Down, Qt.Key.Key_Down, Qt.Key.Key_Down, Qt.Key.Key_Return)  # Detalles
    button_keys = (Qt.Key.Key_Down, Qt.Key.Key_Down, Qt.Key.Key_Down, Qt.Key.Key_Return)  # Filtrar, Quitar, Detalles

    # A. the list: the keyboard Menu key (the real key event first; the context-menu event it stands for as fallback)
    seen_a: dict[str, Any] = {}
    prompts.details_steps = [reader(seen_a, "36-details-from-list")]
    w.coded_quotations.setFocus()
    wait_until(app, lambda: QApplication.focusWidget() is w.coded_quotations)
    report_a = drive_menu(*list_keys)
    QTest.keyClick(w.coded_quotations, Qt.Key.Key_Menu)
    menu_key_works = prompts.details_opened == 1
    if not menu_key_works:  # this Qt platform does not turn the synthetic Menu key into the context-menu event
        wait_until(app, lambda: report_a.get("opened") is not None)
        prompts.details_steps = [reader(seen_a, "36-details-from-list")]
        report_a = drive_menu(*list_keys)
        origin = w.coded_quotations.mapToGlobal(QPoint(5, 5))
        QApplication.sendEvent(
            w.coded_quotations, QContextMenuEvent(QContextMenuEvent.Reason.Keyboard, QPoint(5, 5), origin)
        )
    run.facts["a92f_menu_key_event"] = "real key" if menu_key_works else "context-menu event (keyboard reason)"
    run.check(
        "the list's keyboard menu opened and offers the details",
        report_a.get("opened") is True,
        shown(report_a),
    )
    run.check(
        "the menu offered all four entries to the keyboard, in order",
        report_a.get("enabled")
        == [
            messages.VIEW_QUOTATION_CONTEXT,
            messages.FILTER_QUOTATIONS,
            messages.CLEAR_QUOTATION_FILTERS,
            messages.RETRIEVAL_DETAILS,
        ],
        shown(report_a),
    )
    list_actions = report_a.get("enabled_actions") or []
    run.check(
        "the four entries are the window's own actions, in order (identity, not wording)",
        len(list_actions) == 4
        and all(
            got is want
            for got, want in zip(
                list_actions,
                (
                    w.action_view_context,
                    w.action_filter_retrieval,
                    w.action_clear_retrieval_filter,
                    w.action_retrieval_details,
                ),
                strict=True,
            )
        ),
        shown(report_a),
    )
    run.check(
        "the details opened from the list's menu with the keyboard only",
        prompts.details_opened >= 1 and seen_a.get("is_details_window") is True,
        str(seen_a.get("is_details_window")),
    )
    run.check(
        "the details window has the focus on its read-only text, and Tab reaches Cerrar",
        seen_a.get("focus_on_text") is True and seen_a.get("read_only") is True and seen_a.get("tab_to") == "Cerrar",
        str({k: seen_a.get(k) for k in ("focus_on_text", "read_only", "tab_to")}),
    )
    run.check(
        "the whole information equals the oracle's: summary sentence, criteria by name, whole counts",
        seen_a.get("text") == expected_text,
        f"{seen_a.get('text')!r} != {expected_text!r}",
    )
    run.check(
        "the accessible description and details identify the same group and retrieval counts",
        seen_a.get("text") is not None
        and summary.accessibleDescription() == summary_full + "\nGrupos: \u00abNorte\u00bb"
        and "Grupos: \u00abNorte\u00bb" in seen_a["text"]
        and label.text() in seen_a["text"],
    )
    run.check("Escape closed the details and the focus is back on the list", back_to(w.coded_quotations))

    # B. the Filtros button: the keyboard opens its menu
    seen_b: dict[str, Any] = {}
    prompts.details_steps = [reader(seen_b, "37-details-from-button")]
    w.retrieval_filter_button.setFocus()
    wait_until(app, lambda: QApplication.focusWidget() is w.retrieval_filter_button)
    report_b = drive_menu(*button_keys)
    QTest.keyClick(w.retrieval_filter_button, Qt.Key.Key_Space)  # the menu of a tool button opens without blocking
    wait_until(
        app,
        lambda: (
            report_b.get("opened") is not None
            and prompts.details_opened >= (2 if report_b.get("opened") else 0)
            and QApplication.activeModalWidget() is None
            and QApplication.activePopupWidget() is None
        ),
    )
    run.check(
        "the Filtros button's menu opened with the keyboard",
        report_b.get("opened") is True,
        shown(report_b),
    )
    run.check(
        "the same whole text opened from the Filtros button",
        seen_b.get("text") == expected_text and seen_b.get("is_details_window") is True,
        str(seen_b.get("text")),
    )
    run.check(
        "Escape closed the details and the focus is back on the Filtros button", back_to(w.retrieval_filter_button)
    )
    run.check(
        "asking for the details twice requested nothing, advanced no sequence and changed no layout",
        (list(w.request_log), w._retrieval_seq, w._retrieval_options_seq) == quiet and measure() == before,
        f"{measure()} != {before}",
    )
    run.facts["geometry"]["a92f details closed"] = before

    # C. the other states, read through the same window
    def read_state() -> str:
        seen: dict[str, Any] = {}
        prompts.details_steps = [reader(seen, press_tab=False)]
        w.action_retrieval_details.trigger()
        return str(seen.get("text"))

    run.apply(run.criteria(groups=("Vac\u00edo",)))
    empty_text = read_state()
    run.check(
        "no matching quotations: the empty result is described, not a failure",
        messages.RETRIEVAL_FILTER_NO_MATCH in empty_text
        and "Documentos en el filtro: 0 de" in empty_text
        and messages.RETRIEVAL_DETAILS_FAILED not in empty_text,
        empty_text,
    )
    import aspicioqda.ui.worker as worker_module  # the worker looks this name up at call time (a run-time seam)

    real_retrieve = vars(worker_module)["retrieve_filtered"]

    def broken_retrieve(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("synthetic failure")

    vars(worker_module)["retrieve_filtered"] = broken_retrieve
    try:
        run.include(False)
        run.settle()
    finally:
        vars(worker_module)["retrieve_filtered"] = real_retrieve
    failed_text = read_state()
    run.check(
        "failed: the details say the retrieval failed and show no counts, never the older ones",
        w._retrieval_filter_state == "failed"
        and messages.RETRIEVAL_DETAILS_FAILED in failed_text
        and messages.RETRIEVAL_FILTER_FAILED in failed_text
        and "Citas con filtro" not in failed_text,
        failed_text,
    )
    run.include(True)
    w.action_clear_retrieval_filter.trigger()
    run.settle()
    unfiltered_text = read_state()
    run.check(
        "unfiltered: the details say so and give the whole unfiltered counts",
        unfiltered_text
        == messages.retrieval_details_text(summary="", criteria=[], outcome="counts", counts=label.text())
        and w._retrieval_filter == EMPTY_RETRIEVAL_FILTER,
        unfiltered_text,
    )
    run.check("no script failure inside a details window", not prompts.failures, str(prompts.failures))
    run.facts["a92f"] = {
        "details_text": expected_text,
        "empty_text": empty_text,
        "failed_text": failed_text,
        "unfiltered_text": unfiltered_text,
        "menu_enabled_entries": report_a.get("enabled"),
    }


def run_ghost(run: Run) -> None:
    """A reference removed behind the window's back: the filtered retrieval fails closed; the dialog lists the ghost."""
    w, p, world = run.window, run.prompts, run.world
    run.scenario = "14 a reference that no longer exists"
    w.close_project()
    wait_until(run.app, lambda: not w._project_open and w.idle)
    run.project = run.ghost_project
    p.path = run.ghost_project
    w.action_open.trigger()
    wait_until(run.app, lambda: w.documents.count() == 6 and w.idle)
    run.select_code("E")
    run.include(True)
    criteria = run.criteria(groups=("Sur",), values={"Sector": (EDUCACION,)})
    run.apply(criteria, "30-ghost-before")
    run.matches_oracle("before the reference is removed", "E", True, criteria)
    conn = sqlite3.connect(run.ghost_project.as_posix(), timeout=5)
    removed = False
    error = ""
    try:
        conn.execute("DELETE FROM document_group_member WHERE group_id = ?", (world.groups["Sur"],))
        conn.execute("DELETE FROM document_group WHERE id = ?", (world.groups["Sur"],))
        conn.commit()
        removed = True
    except sqlite3.Error as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        conn.close()
    run.check(
        "a group was removed from the stored project, outside the window's change handlers (scratch copy)",
        removed,
        error,
    )
    if not removed:
        return
    mark = len(w.request_log)
    run.include(False)  # the window asks for a filtered retrieval of criteria that name the removed group
    run.settle()
    asked = [n for _i, n, s in w.request_log[mark:] if s == "queued"]
    panel = run.panel()
    run.check(
        "the filtered retrieval fails closed: no quotation and no count are shown",
        panel["ids"] == [] and panel["counts"] == "",
    )
    run.check(
        "the filter is shown as active with an error, never as an unfiltered list",
        panel["state"] == "failed"
        and panel["summary"] == messages.RETRIEVAL_FILTER_FAILED_SHORT
        and w._retrieval_filter == criteria,
    )
    run.check(
        "the banner says no unfiltered quotations are shown",
        w.banner.text().endswith(messages.RETRIEVAL_FILTER_FAILED),
        w.banner.text(),
    )
    run.check(
        "the criteria were NOT pruned by the retrieval error (documented fail-closed policy)",
        w._retrieval_filter == criteria and "Se quit" not in w.banner.text(),
    )
    run.check(
        "the retrieval error did NOT trigger an options refresh (documented difference from the A7.6 navigator)",
        "LoadRetrievalFilterOptions" not in asked and "LoadCodeRetrieval" not in asked,
        str(asked),
    )
    run.shot("31-ghost-fail-closed")
    seen: dict[str, Any] = {}

    def inspect_ghost(modal: RetrievalFilterDialog) -> None:
        seen["labels"] = modal.labels()
        seen["sections"] = section_titles(modal)
        seen["checked_stale"] = [
            item.text(0)
            for item, data in modal._choices()
            if data[0].startswith("stale") and item.checkState(0) == Qt.CheckState.Checked
        ]
        seen["round_trip"] = modal.retrieval_filter() == criteria

    p.retrieval_steps = [run.dialog_step(None, "32-dialog-ya-no-existen", apply=False, inspect=inspect_ghost)]
    w.action_filter_retrieval.trigger()
    run.settle()
    run.check(
        "the real dialog lists the removed group under 'Ya no existen', checked",
        "Ya no existen" in seen["sections"]
        and len(seen["checked_stale"]) == 1
        and "Grupo que ya no existe" in seen["checked_stale"][0],
        str(seen),
    )
    run.check(
        "the dialog keeps the missing reference in what it returns (it prunes nothing itself)", bool(seen["round_trip"])
    )
    run.check(
        "cancelling the dialog left the criteria and the failed state as they were",
        w._retrieval_filter == criteria and w._retrieval_filter_state == "failed",
    )

    # the person unchecks the ghost and applies
    def repair(modal: RetrievalFilterDialog) -> None:
        for item, data in modal._choices():
            if data[0].startswith("stale"):
                item.setCheckState(0, Qt.CheckState.Unchecked)
        press(modal, messages.FILTER_APPLY)

    p.retrieval_steps = [repair]
    w.action_filter_retrieval.trigger()
    run.settle()
    wait_until(run.app, lambda: w._retrieval_filter_state != "pending")
    repaired = RetrievalFilter.of(documents=DocumentFilter.of([], list(criteria.documents.conditions)))
    run.check(
        "unchecking the ghost and applying repairs the filter",
        w._retrieval_filter == repaired and w._retrieval_filter_state == "ready",
    )
    run.matches_oracle("after repairing", "E", False, repaired)
    run.shot("33-ghost-repaired")
    # the other recovery: clear
    w.action_clear_retrieval_filter.trigger()
    run.settle()
    run.check(
        "clearing restores the unfiltered retrieval",
        w._retrieval_filter == EMPTY_RETRIEVAL_FILTER and w.coded_quotations.count() > 0,
    )


def run_integrity(run: Run) -> None:
    """After the window is closed: the stored research data was never touched by filtering, and both files are sound."""
    run.scenario = "15 integrity of the stored data"
    if not run.before_everything:
        run.check("the baseline of the stored data was taken", False)
        return
    tables = ("quotation", "coding", "code", "document", "source_revision")
    for label, path in (
        ("main project", run.main_project),
        ("scratch copy used for the removed reference", run.ghost_project),
    ):
        after = project_dump(path)
        for table in tables:
            run.check(
                f"{label}: table {table} is identical to the freshly built project",
                run.before_everything[table] == after[table],
            )
        opened = ProjectSession.open(path)
        assert isinstance(opened, SessionOpened), opened
        try:
            store, _author = session_store(opened.session)
            report = check_full(store)
            run.check(
                f"{label}: the full integrity check is clean and complete",
                report.is_clean and report.complete,
                str(report.totals),
            )
        finally:
            opened.session.close()
    run.facts["tables_compared"] = list(tables)
    run.facts["table_names"] = sorted(run.before_everything)


@contextmanager
def seeded(defect: str | None) -> Iterator[None]:
    """A defect injected at run time (the production code is never edited): the run must then fail."""
    if defect is None:
        yield
        return
    original_current = MainWindow._retrieval_is_current
    original_options = MainWindow._retrieval_options_current
    restore_counts: Callable[[], None] = lambda: None  # noqa: E731
    if defect == "wrapped-counts":  # Stage A9.2e: the filtered counts wrap again, as in A9.2d
        from aspicioqda.ui.main_window import _CountsLabel  # imported here: the earlier stages' code has no such label

        original_show = _CountsLabel.show_counts

        def wrapped_again(self: _CountsLabel, text: str, abridged: str = "") -> None:
            original_show(self, text)

        _CountsLabel.show_counts = wrapped_again  # type: ignore[method-assign]

        def restore_counts() -> None:
            _CountsLabel.show_counts = original_show  # type: ignore[method-assign]

    if defect == "stale-guard":

        def ignoring_sequence(
            self: MainWindow, code_id: str, include: bool, seq: int, criteria: Any = EMPTY_RETRIEVAL_FILTER
        ) -> bool:
            return (
                self.codes.current_code_id() == code_id
                and self.include_subcodes.isChecked() == include
                and self._retrieval_filter == criteria
            )

        MainWindow._retrieval_is_current = ignoring_sequence  # type: ignore[method-assign]
    elif defect == "options-guard":
        MainWindow._retrieval_options_current = lambda self, seq, generation: True  # type: ignore[method-assign]
    try:
        yield
    finally:
        MainWindow._retrieval_is_current = original_current  # type: ignore[method-assign]
        MainWindow._retrieval_options_current = original_options  # type: ignore[method-assign]
        restore_counts()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scratch", required=True)
    parser.add_argument("--shots")
    parser.add_argument("--seeded-defect", choices=["stale-guard", "options-guard", "wrapped-counts"])
    args = parser.parse_args(argv)
    scratch = Path(args.scratch).resolve()
    if REPO in scratch.parents or scratch == REPO:
        raise SystemExit("--scratch must be outside the repository")
    if scratch.exists() and any(scratch.iterdir()):
        raise SystemExit(f"--scratch must be a new or empty folder: {scratch}")
    scratch.mkdir(parents=True, exist_ok=True)
    shots = Path(args.shots).resolve() if args.shots else None
    if shots is not None:
        shots.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    if app.platformName() != "windows":
        raise SystemExit(f"this acceptance runs on the native Windows Qt platform only (got {app.platformName()!r})")
    run = Run(app, scratch, shots)
    with seeded(args.seeded_defect):
        try:
            run_scenarios(run, args.seeded_defect)
            run_compact(run)
            run_details(run)
            run_ghost(run)
        except Exception as exc:  # report, never crash: the JSON below is the evidence
            run.checks[f"{run.scenario}: the scenario ran to its end"] = False
            frames = [f"{f.name}:{f.lineno}" for f in traceback.extract_tb(exc.__traceback__) if f.filename == __file__]
            run.details[f"{run.scenario}: the scenario ran to its end"] = f"{type(exc).__name__}: {exc} at {frames}"
    run.scenario = "15 shutdown"
    run.check("no script failure inside a dialog step", not run.prompts.failures, str(run.prompts.failures))
    run.window.close()
    run.check("the worker finished", run.window.worker.isFinished())
    for path in (run.project, run.ghost_project):
        with acquire_project_lock(path, retry_seconds=0):
            pass
    run.check("both project locks are free", True)
    if not args.seeded_defect:
        run_integrity(run)
    passed = sum(run.checks.values())
    facts = run.facts
    facts["checks_passed"] = passed
    facts["checks_total"] = len(run.checks)
    facts["failed_checks"] = {k: run.details.get(k, "") for k, ok in run.checks.items() if not ok}
    facts["seeded_defect"] = args.seeded_defect
    json.dump(facts, sys.stdout, indent=1, ensure_ascii=True, default=str)
    print()
    return 0 if all(run.checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
