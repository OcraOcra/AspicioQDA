"""Stage A9.2a: ``retrieval_filter_options``, the documents plus the A7.6 filter options in one read transaction.

Synthetic data only (the A9.1a world: six documents, three groups, four typed attributes with values). The expectations
are the established A7.6 results (``document_filter_options``, ``list_documents``) and plain read-only SQL; nothing
here regenerates a golden.
"""

import importlib.util
import inspect
import sqlite3
import sys
import unicodedata
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from aspicioqda.app import document_filters
from aspicioqda.app.document_filters import (
    DocumentFilterOptions,
    document_filter_options,
    filter_documents,
    include_selected,
    matching_document_ids,
    read_document_filter_options,
)
from aspicioqda.app.queries import list_documents
from aspicioqda.app.retrieval import (
    DocumentChoice,
    RetrievalFilterOptions,
    retrieval_filter_options,
)
from aspicioqda.app.session import ProjectSession, session_store
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.document_filter import EMPTY_FILTER, AttributeCondition, DocumentFilter
from aspicioqda.domain.errors import AppError
from aspicioqda.storage import repo
from aspicioqda.storage.integrity import check_full

NBSP = chr(0xA0)
EDUCATION = "Educaci" + chr(0xF3) + "n"
EDUCATION_NFD = unicodedata.normalize("NFD", EDUCATION)

TOOL = Path(__file__).resolve().parents[2] / "tools" / "a91a_golden.py"


def _load_tool() -> ModuleType:
    name = "a91a_golden"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses resolve their annotations through the module registry
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def world(tmp_path: Path) -> Iterator[Any]:
    built = _load_tool().build_world(tmp_path / "world")
    yield built
    built.close()


# --- the result contract ---------------------------------------------------------------------------------------


def test_the_options_carry_the_a76_options_unchanged(world: Any) -> None:
    options = retrieval_filter_options(world.session)
    assert isinstance(options, RetrievalFilterOptions)
    assert isinstance(options.filters, DocumentFilterOptions)
    assert options.filters == document_filter_options(world.session)  # the very same representation and values


def test_the_documents_are_complete_and_in_the_ordinary_list_order(world: Any) -> None:
    options = retrieval_filter_options(world.session)
    listed = list_documents(world.session)
    assert [(d.document_id, d.name) for d in options.documents] == [(d.document_id, d.name) for d in listed]
    assert [d.name for d in options.documents] == ["Uno", "Dos", "Tres", "Cuatro", "Cinco", "Seis"]
    assert all(type(d) is DocumentChoice for d in options.documents)
    assert options.document_ids == frozenset(world.documents.values())
    assert options.filters.document_count == len(options.documents) == 6  # one snapshot


def test_the_options_are_immutable_and_hashable_value_objects(world: Any) -> None:
    options = retrieval_filter_options(world.session)
    assert options == retrieval_filter_options(world.session)
    with pytest.raises(AttributeError):
        options.documents = ()  # type: ignore[misc]
    with pytest.raises(AttributeError):
        options.documents[0].name = "otro"  # type: ignore[misc]
    assert isinstance(options.documents, tuple)


def test_an_empty_project_has_no_documents_and_empty_options(tmp_path: Path) -> None:
    from aspicioqda.app.session import SessionOpened

    opened = ProjectSession.create(tmp_path / "vacio.aspicio", project_name="Vacio", author_name="Autoria")
    assert isinstance(opened, SessionOpened)
    try:
        options = retrieval_filter_options(opened.session)
    finally:
        opened.session.close()
    assert options == RetrievalFilterOptions((), DocumentFilterOptions(0, (), ()))


def test_the_canonical_values_counts_and_missing_semantics_are_those_of_a76(world: Any) -> None:
    filters = retrieval_filter_options(world.session).filters
    by_name = {a.name: a for a in filters.attributes}
    active = by_name["Activo"]
    assert [(v.value, v.count) for v in active.values] == [("true", 2), ("false", 1)]  # true then false
    assert active.missing_count == 3  # Cuatro, Cinco and Seis have no row: missing is not false
    sector = by_name["Sector"]
    held = {v.value: v.count for v in sector.values}
    assert {EDUCATION, EDUCATION_NFD} <= held.keys()  # NFC and NFD stay two distinct stored values
    assert held["Salud"] == 2 and held["Salud" + NBSP] == 1  # a no-break space is a different value
    assert sector.missing_count == 1
    assert by_name["Cifra"].value_type is AttributeType.NUMBER
    assert [v.value for v in by_name["Cifra"].values] == ["-0.25", "3.5", "1234567890123456789012345678"]
    assert {g.name: g.member_count for g in filters.groups} == {"Municipio A": 3, "Municipio B": 2, "Sin miembros": 0}


def test_a_selected_value_nobody_holds_still_works_with_include_selected(world: Any) -> None:
    sector = world.attributes["Sector"]
    criteria = DocumentFilter.of((), [AttributeCondition(sector, frozenset({"Valor que nadie tiene"}), False)])
    options = retrieval_filter_options(world.session)
    widened = include_selected(options.filters, criteria)
    chosen = {v.value: v.count for v in next(a for a in widened.attributes if a.attribute_id == sector).values}
    assert chosen["Valor que nadie tiene"] == 0
    assert widened == include_selected(document_filter_options(world.session), criteria)


# --- one read transaction, no write, no nested read -----------------------------------------------------------


def test_the_query_opens_exactly_one_read_transaction_and_never_a_write_transaction(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, _author = session_store(world.session)
    opened: list[str] = []
    real_read = type(store).read

    def counting_read(self: Any) -> Any:
        opened.append("read")
        return real_read(self)

    def refusing_transaction(self: Any) -> Any:
        raise AssertionError("the options query must not open a write transaction")

    monkeypatch.setattr(type(store), "read", counting_read)
    monkeypatch.setattr(type(store), "transaction", refusing_transaction)
    retrieval_filter_options(world.session)
    assert opened == ["read"]  # not a read for the documents plus another for the options
    opened.clear()
    document_filter_options(world.session)
    assert opened == ["read"]  # A7.6 stays one read as well


def test_the_reader_level_helper_opens_no_transaction_of_its_own(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    expected = document_filter_options(world.session)
    store, _author = session_store(world.session)
    with store.read() as read:
        inside: list[str] = []
        monkeypatch.setattr(type(store), "read", lambda self: inside.append("nested"))
        monkeypatch.setattr(type(store), "transaction", lambda self: inside.append("write"))
        found = read_document_filter_options(read)
        monkeypatch.undo()
    assert inside == [] and found == expected


def test_nothing_can_write_between_the_documents_and_the_options(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """After the document list is read and before the options are, another connection tries to commit a change: the
    shared lock of the one read transaction is held to the end, so it is refused and the snapshot stays consistent."""
    outsider = sqlite3.connect(world.path, timeout=0, isolation_level=None)
    attempts: list[str] = []
    real = repo.list_attribute_value_counts

    def interleaving_write(read: Any, *args: Any, **kwargs: Any) -> Any:  # called inside the options part
        outsider.execute("BEGIN IMMEDIATE")
        outsider.execute("UPDATE document SET name = 'Cambiado' WHERE name = 'Uno'")
        try:
            outsider.execute("COMMIT")
            attempts.append("committed")
        except sqlite3.OperationalError:
            outsider.execute("ROLLBACK")
            attempts.append("blocked")
        return real(read, *args, **kwargs)

    monkeypatch.setattr(repo, "list_attribute_value_counts", interleaving_write)
    try:
        options = retrieval_filter_options(world.session)
    finally:
        monkeypatch.undo()
        outsider.close()
    assert attempts == ["blocked"]
    assert options.documents[0].name == "Uno"
    assert options.filters.document_count == len(options.documents)


def test_the_query_changes_nothing_and_leaves_a_clean_project(world: Any) -> None:
    def dump() -> list[tuple[Any, ...]]:
        conn = sqlite3.connect(f"file:{world.path.as_posix()}?mode=ro", uri=True)
        try:
            names = [r[0] for r in conn.execute("SELECT name FROM sqlite_schema WHERE type = 'table' ORDER BY name")]
            return [(n, *conn.execute(f'SELECT * FROM "{n}" ORDER BY 1, 2').fetchall()) for n in names]
        finally:
            conn.close()

    before = dump()
    retrieval_filter_options(world.session)
    assert dump() == before
    store, _author = session_store(world.session)
    report = check_full(store)
    assert report.is_clean and report.complete, report.violations


# --- fail closed, and A7.6 is untouched --------------------------------------------------------------------------


def test_a_damaged_stored_attribute_fails_closed_exactly_like_a76(world: Any) -> None:
    raw = sqlite3.connect(world.path, isolation_level=None)
    try:
        raw.execute("PRAGMA foreign_keys = OFF")
        raw.execute("PRAGMA ignore_check_constraints = ON")
        raw.execute("UPDATE attribute SET value_type = 'inexistente' WHERE name = 'Cifra'")
    finally:
        raw.close()
    with pytest.raises(AppError) as old:
        document_filter_options(world.session)
    with pytest.raises(AppError) as new:
        retrieval_filter_options(world.session)
    assert type(new.value) is type(old.value) and new.value.code == old.value.code
    assert new.value.detail == old.value.detail  # nothing partial, nothing repaired


def test_the_a76_public_api_is_unchanged(world: Any) -> None:
    assert list(inspect.signature(document_filter_options).parameters) == ["session"]
    assert list(inspect.signature(filter_documents).parameters) == ["session", "criteria"]
    assert list(inspect.signature(matching_document_ids).parameters) == ["read", "criteria"]
    assert list(inspect.signature(include_selected).parameters) == ["options", "criteria"]
    assert list(inspect.signature(read_document_filter_options).parameters) == ["read"]
    assert document_filters.document_filter_options(world.session) == retrieval_filter_options(world.session).filters
    assert filter_documents(world.session, EMPTY_FILTER).total == 6
