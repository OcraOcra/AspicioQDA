"""A9.1a: ``matching_document_ids(read, criteria)``, the document filter on a read transaction the caller opened.

The helper exists so that another read query can apply the A7.6 filter inside its own read transaction (SQLite
refuses a nested read). These tests pin its contract: it never opens, commits or ends a transaction, it returns
exactly what ``filter_documents`` returns (results and typed errors) for every golden filter case, it works on any
``Reader``, it leaves the caller's transaction usable, and it validates before reading anything.
"""

import importlib.util
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from aspicioqda.app.document_filters import FilteredDocuments, filter_documents, matching_document_ids
from aspicioqda.app.session import session_store
from aspicioqda.domain.document_filter import EMPTY_FILTER, AttributeCondition, DocumentFilter
from aspicioqda.domain.errors import AppError, ErrorCode, InternalError, ValidationError
from aspicioqda.domain.ids import AttributeId, DocumentGroupId, new_id
from aspicioqda.storage import repo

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


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    """The A9.1a synthetic project: 6 documents, 3 groups, 4 attributes (one of each type) with values."""
    tool = _load_tool()
    built = tool.build_world(tmp_path_factory.mktemp("a91a_reader") / "world")
    yield built
    built.close()


def _cases(world: Any) -> list[tuple[str, DocumentFilter]]:
    tool = _load_tool()
    return [(name, tool.criteria_for(world, groups, conditions)) for name, groups, conditions in tool.FILTER_CASES]


def _error_of(call: Callable[[], object]) -> tuple[str, str, tuple[str, ...], dict[str, Any]]:
    with pytest.raises(AppError) as caught:
        call()
    exc = caught.value
    return (type(exc).__name__, str(exc.code), exc.entity_ids, dict(exc.detail))


# --- the same answer as filter_documents -----------------------------------------------------------------------------


def test_the_helper_returns_exactly_what_filter_documents_returns_for_every_golden_case(world: Any) -> None:
    store, _author = session_store(world.session)
    cases = _cases(world)
    assert len(cases) >= 30
    for name, criteria in cases:
        expected = filter_documents(world.session, criteria)
        with store.read() as read:
            found = matching_document_ids(read, criteria)
        assert isinstance(found, FilteredDocuments)
        assert found == expected, name  # criteria, ids (once each, list order) and total
        assert found.criteria is criteria
        assert len(set(found.document_ids)) == len(found.document_ids)


def test_the_helper_refuses_exactly_what_filter_documents_refuses(world: Any) -> None:
    store, _author = session_store(world.session)
    tool = _load_tool()
    refused: dict[str, DocumentFilter] = {
        "unknown_group": DocumentFilter(frozenset({DocumentGroupId(new_id())})),
        "unknown_attribute": DocumentFilter(conditions=(AttributeCondition(AttributeId(new_id()), frozenset({"x"})),)),
        "number_not_canonical": tool.criteria_for(world, (), {"Cifra": (("1.50",), False)}),
        "date_not_a_real_date": tool.criteria_for(world, (), {"Fecha": (("2026-02-30",), False)}),
        "boolean_wrong_case": tool.criteria_for(world, (), {"Activo": (("True",), False)}),
        "text_empty_value": tool.criteria_for(world, (), {"Sector": (("",), False)}),
    }
    for name, criteria in refused.items():

        def through_query(c: DocumentFilter = criteria) -> object:
            return filter_documents(world.session, c)

        via_query = _error_of(through_query)
        with store.read() as read:

            def through_helper(c: DocumentFilter = criteria, r: Any = read) -> object:
                return matching_document_ids(r, c)

            via_helper = _error_of(through_helper)
        assert via_helper == via_query, name
        assert via_helper[1] in {"REFERENCE_NOT_FOUND", "CONSTRAINT_VIOLATION"}


def test_the_helper_checks_the_type_of_the_criteria_before_reading_anything(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, _author = session_store(world.session)
    statements = 0
    original = repo._reader

    def counting(q: Any) -> Any:
        nonlocal statements
        statements += 1
        return original(q)

    with store.read() as read:
        monkeypatch.setattr(repo, "_reader", counting)
        with pytest.raises(ValidationError) as caught:
            matching_document_ids(read, object())  # type: ignore[arg-type]  # deliberately the wrong type
    assert caught.value.code is ErrorCode.CONSTRAINT_VIOLATION and caught.value.detail["reason"] == "criteria_type"
    assert statements == 0  # nothing was read


# --- no transaction of its own ---------------------------------------------------------------------------------------


def test_the_helper_never_opens_a_transaction(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Inside a read the caller opened, the helper adds no read and no write transaction."""
    store, _author = session_store(world.session)
    opened: list[str] = []
    real_read, real_transaction = type(store).read, type(store).transaction

    def counting_read(self: Any) -> Any:
        opened.append("read")
        return real_read(self)

    def counting_transaction(self: Any) -> Any:
        opened.append("write")
        return real_transaction(self)

    monkeypatch.setattr(type(store), "read", counting_read)
    monkeypatch.setattr(type(store), "transaction", counting_transaction)
    with store.read() as read:
        assert opened == ["read"]  # the caller's own
        for _name, criteria in _cases(world):
            matching_document_ids(read, criteria)
        assert opened == ["read"]  # still only the caller's: the helper opened none
    opened.clear()
    filter_documents(world.session, _cases(world)[1][1])
    assert opened == ["read"]  # the public query still opens exactly one


def test_the_public_query_cannot_run_inside_an_open_read_but_the_helper_can(world: Any) -> None:
    """Why the helper exists: ``filter_documents`` inside another read is a nested transaction and is refused."""
    store, _author = session_store(world.session)
    criteria = _cases(world)[1][1]
    expected = filter_documents(world.session, criteria)  # taken before the caller's read is opened
    with store.read() as read:
        with pytest.raises(InternalError) as caught:
            filter_documents(world.session, criteria)
        assert caught.value.code is ErrorCode.NESTED_TRANSACTION
        assert matching_document_ids(read, criteria) == expected  # the helper answers in the caller's snapshot


def test_the_callers_transaction_stays_open_and_usable_after_the_helper(world: Any) -> None:
    store, _author = session_store(world.session)
    criteria = _cases(world)[1][1]
    with store.read() as read:
        before = repo.list_documents(read)
        first = matching_document_ids(read, criteria)
        again = matching_document_ids(read, criteria)  # not closed, not consumed, same snapshot
        assert first == again
        assert repo.list_documents(read) == before  # the same handle still answers
        assert first.total == len(before)
    # and the store is left in its ordinary state: a new read and a new write transaction open normally
    with store.read() as fresh:
        assert len(repo.list_documents(fresh)) == first.total
    with store.transaction() as tx:
        assert len(repo.list_documents(tx)) == first.total


def test_the_helper_accepts_any_reader_including_the_write_transaction_of_a_command(world: Any) -> None:
    store, _author = session_store(world.session)
    for _name, criteria in _cases(world)[:12]:
        with store.read() as read:
            via_read = matching_document_ids(read, criteria)
        with store.transaction() as tx:  # a command that must check the same filter in its own transaction
            via_write = matching_document_ids(tx, criteria)
        assert via_write == via_read


def test_the_helper_and_the_query_run_the_same_statements(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    store, _author = session_store(world.session)
    original = repo._reader

    def count(call: Callable[[], object]) -> int:
        statements = 0

        def counting(q: Any) -> Any:
            nonlocal statements
            statements += 1
            return original(q)

        with monkeypatch.context() as patch:
            patch.setattr(repo, "_reader", counting)
            call()
        return statements

    for criteria in (*(c for _n, c in _cases(world)[:8]), EMPTY_FILTER):

        def through_helper(c: DocumentFilter = criteria) -> None:
            with store.read() as read:
                matching_document_ids(read, c)

        def through_query(c: DocumentFilter = criteria) -> None:
            filter_documents(world.session, c)

        assert count(through_helper) == count(through_query) > 0
