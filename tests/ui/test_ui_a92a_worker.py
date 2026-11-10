"""Stage A9.2a: the worker requests ``LoadRetrievalFilterOptions`` and ``LoadFilteredCodeRetrieval``.

A real ``SessionWorker`` thread is driven directly (no main window, no request sequence): requests are submitted and
the ``Reply`` objects collected. Synthetic data only (the A9.1a world). The worker only delegates; the expectations are
the application results computed before the project was handed to the worker, so a worker that changed, dropped or
translated anything would differ. Nothing here touches the window's per-panel request sequence (that is A9.2c).
"""

import importlib.util
import sys
import typing
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication

from aspicioqda.app.document_filters import (
    DocumentFilterOptions,
    FilteredDocuments,
    document_filter_options,
    filter_documents,
)
from aspicioqda.app.retrieval import (
    CodeRetrieval,
    FilteredRetrieval,
    RetrievalFilterOptions,
    retrieval_filter_options,
    retrieve_by_code,
    retrieve_filtered,
)
from aspicioqda.app.session import session_store
from aspicioqda.domain.document_filter import EMPTY_FILTER, AttributeCondition, DocumentFilter
from aspicioqda.domain.ids import AttributeId, CodeId, DocumentGroupId, DocumentId, new_id
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER, RetrievalFilter
from aspicioqda.ui import worker as worker_module
from aspicioqda.ui.worker import (
    CloseProject,
    ErrorInfo,
    LoadCodeRetrieval,
    LoadFilteredCodeRetrieval,
    LoadFilteredDocuments,
    LoadFilterOptions,
    LoadRetrievalFilterOptions,
    OpenProject,
    ProjectOpened,
    Reply,
    Request,
    SessionWorker,
)

from .conftest import wait_until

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


@dataclass
class Expected:
    """What the application layer returns for the same project, computed before the worker opened it."""

    path: Path
    codes: dict[str, CodeId]
    documents: dict[str, DocumentId]
    groups: dict[str, DocumentGroupId]
    options: RetrievalFilterOptions
    a76_options: DocumentFilterOptions
    criteria: RetrievalFilter
    filtered: FilteredRetrieval
    unfiltered: CodeRetrieval
    unfiltered_direct: CodeRetrieval
    matching_documents: tuple[DocumentId, ...]
    store_type: type


@pytest.fixture
def expected(tmp_path: Path) -> Iterator[Expected]:
    tool = _load_tool()
    world = tool.build_world(tmp_path / "world")
    try:
        sector = world.attributes["Sector"]
        criteria = RetrievalFilter(
            document_ids=frozenset({world.documents["Uno"], world.documents["Dos"], world.documents["Tres"]}),
            documents=DocumentFilter.of(
                {world.groups["Municipio A"]}, [AttributeCondition(sector, frozenset({"Salud"}), True)]
            ),
        )
        session = world.session
        raiz = world.codes["Raiz"]
        result = Expected(
            world.path,
            dict(world.codes),
            dict(world.documents),
            dict(world.groups),
            retrieval_filter_options(session),
            document_filter_options(session),
            criteria,
            retrieve_filtered(session, raiz, True, criteria),
            retrieve_by_code(session, raiz, True),
            retrieve_by_code(session, raiz, False),
            filter_documents(session, criteria.documents).document_ids,
            type(session_store(session)[0]),
        )
    finally:
        world.close()  # releases the project lock: the worker opens it next
    yield result


class Harness:
    """A started ``SessionWorker`` and the replies it has sent (collected on the GUI thread)."""

    def __init__(self, qapp: QApplication) -> None:
        self.qapp = qapp
        self.worker = SessionWorker()
        self.replies: dict[int, Reply] = {}
        self.order: list[int] = []
        self.worker.replied.connect(self._collect)
        self.worker.start()

    def _collect(self, reply: Reply) -> None:
        self.replies[reply.request_id] = reply
        self.order.append(reply.request_id)

    def call(self, request: Request) -> Reply:
        request_id = self.worker.submit(request)
        wait_until(self.qapp, lambda: request_id in self.replies)
        return self.replies[request_id]

    def value[T](self, request: Request, kind: type[T]) -> T:
        """The successful reply value of ``request``, checked to be exactly a ``kind``."""
        reply = self.call(request)
        assert reply.error is None, reply.error
        assert type(reply.value) is kind
        return reply.value

    def open(self, path: Path) -> None:
        reply = self.call(OpenProject(path))
        assert reply.error is None and isinstance(reply.value, ProjectOpened), reply.error

    def stop(self) -> None:
        self.worker.shutdown()
        assert self.worker.isFinished()


@pytest.fixture
def harness(qapp: QApplication) -> Iterator[Harness]:
    built = Harness(qapp)
    yield built
    built.stop()


@pytest.fixture
def opened(harness: Harness, expected: Expected) -> Harness:
    harness.open(expected.path)
    return harness


# --- the new requests ---------------------------------------------------------------------------------------------


def test_the_options_request_returns_the_application_dto(opened: Harness, expected: Expected) -> None:
    reply = opened.call(LoadRetrievalFilterOptions())
    assert reply.error is None
    assert type(reply.value) is RetrievalFilterOptions
    assert reply.value == expected.options
    assert reply.value.filters == expected.a76_options  # the established A7.6 options, unchanged


def test_the_options_documents_match_the_worker_document_list(opened: Harness) -> None:
    options = opened.value(LoadRetrievalFilterOptions(), RetrievalFilterOptions)
    listed = opened.value(worker_module.LoadDocuments(), tuple)
    assert [(d.document_id, d.name) for d in options.documents] == [(d.document_id, d.name) for d in listed]


def test_a_filtered_retrieval_request_returns_the_filtered_retrieval_dto(opened: Harness, expected: Expected) -> None:
    request = LoadFilteredCodeRetrieval(expected.codes["Raiz"], True, expected.criteria)
    reply = opened.call(request)
    assert reply.error is None and reply.request is request
    assert type(reply.value) is FilteredRetrieval
    assert reply.value == expected.filtered
    assert reply.value.criteria == expected.criteria  # the reply carries the criteria it answers
    assert reply.value.retrieval.total_quotations < expected.unfiltered.total_quotations  # the filter did narrow it


def test_the_subcode_toggle_travels_with_the_request(opened: Harness, expected: Expected) -> None:
    value = opened.value(
        LoadFilteredCodeRetrieval(expected.codes["Raiz"], False, EMPTY_RETRIEVAL_FILTER), FilteredRetrieval
    )
    assert value.retrieval == expected.unfiltered_direct
    assert value.retrieval.include_subcodes is False


def test_empty_criteria_give_the_unfiltered_retrieval_through_the_worker(opened: Harness, expected: Expected) -> None:
    filtered = opened.value(
        LoadFilteredCodeRetrieval(expected.codes["Raiz"], True, EMPTY_RETRIEVAL_FILTER), FilteredRetrieval
    )
    plain = opened.value(LoadCodeRetrieval(expected.codes["Raiz"], True), CodeRetrieval)
    assert filtered.retrieval == plain == expected.unfiltered
    assert filtered.documents_in_scope == filtered.documents_total == 6


# --- existing requests are unchanged -----------------------------------------------------------------------------


def test_the_existing_retrieval_and_filter_requests_still_return_their_results(
    opened: Harness, expected: Expected
) -> None:
    assert opened.call(LoadCodeRetrieval(expected.codes["Raiz"], True)).value == expected.unfiltered
    assert opened.call(LoadCodeRetrieval(expected.codes["Raiz"], False)).value == expected.unfiltered_direct
    assert opened.call(LoadFilterOptions()).value == expected.a76_options
    found = opened.value(LoadFilteredDocuments(expected.criteria.documents), FilteredDocuments)
    assert found.document_ids == expected.matching_documents


def test_the_request_union_has_the_two_new_requests_and_keeps_the_old_ones() -> None:
    members = {member.__name__ for member in typing.get_args(Request.__value__)}
    assert {"LoadRetrievalFilterOptions", "LoadFilteredCodeRetrieval"} <= members
    assert {"LoadCodeRetrieval", "LoadFilterOptions", "LoadFilteredDocuments"} <= members
    for name in ("LoadRetrievalFilterOptions", "LoadFilteredCodeRetrieval"):
        assert getattr(worker_module, name).__dataclass_params__.frozen  # immutable requests


# --- errors, ordering and the worker staying alive ---------------------------------------------------------------


def test_typed_errors_travel_unchanged_and_the_worker_keeps_serving(opened: Harness, expected: Expected) -> None:
    raiz = expected.codes["Raiz"]
    unknown_code = opened.call(LoadFilteredCodeRetrieval(CodeId(new_id()), True, EMPTY_RETRIEVAL_FILTER))
    assert unknown_code.value is None and unknown_code.error == ErrorInfo("refusal", "REFERENCE_NOT_FOUND", None)
    unknown_group = opened.call(
        LoadFilteredCodeRetrieval(
            raiz, True, RetrievalFilter(documents=DocumentFilter(frozenset({DocumentGroupId(new_id())})))
        )
    )
    assert unknown_group.error == ErrorInfo("refusal", "REFERENCE_NOT_FOUND", "unknown")
    unknown_document = opened.call(
        LoadFilteredCodeRetrieval(raiz, True, RetrievalFilter(document_ids=frozenset({DocumentId(new_id())})))
    )
    assert unknown_document.error == ErrorInfo("refusal", "REFERENCE_NOT_FOUND", "unknown")
    not_canonical = opened.call(
        LoadFilteredCodeRetrieval(
            raiz,
            True,
            RetrievalFilter(
                documents=DocumentFilter.of(
                    (), [AttributeCondition(_first_attribute(expected), frozenset({"x y"}), False)]
                )
            ),
        )
    )
    assert not_canonical.value is None and not_canonical.error is not None
    assert not_canonical.error.category == "refusal"
    wrong_type = opened.call(LoadFilteredCodeRetrieval(raiz, True, EMPTY_FILTER))  # type: ignore[arg-type]
    assert wrong_type.error == ErrorInfo("refusal", "CONSTRAINT_VIOLATION", "criteria_type")
    # after every failure the worker still answers, with the correct result
    assert opened.call(LoadFilteredCodeRetrieval(raiz, True, expected.criteria)).value == expected.filtered
    assert opened.call(LoadRetrievalFilterOptions()).value == expected.options


def _first_attribute(expected: Expected) -> AttributeId:
    return next(a.attribute_id for a in expected.a76_options.attributes if a.name == "Cifra")


def test_replies_echo_their_request_and_arrive_in_submission_order(opened: Harness, expected: Expected) -> None:
    """The worker never judges freshness: it answers every request, in order, with the request it answers (what the
    window's own sequence will match against, A9.2c)."""
    requests: list[Request] = [
        LoadFilteredCodeRetrieval(expected.codes["Raiz"], True, expected.criteria),
        LoadRetrievalFilterOptions(),
        LoadFilteredCodeRetrieval(expected.codes["Raiz"], False, EMPTY_RETRIEVAL_FILTER),
        LoadFilteredCodeRetrieval(expected.codes["Raiz"], True, expected.criteria),
    ]
    ids = [opened.worker.submit(request) for request in requests]
    wait_until(opened.qapp, lambda: all(i in opened.replies for i in ids))
    assert ids == sorted(ids) and len(set(ids)) == len(ids)
    assert [i for i in opened.order if i in ids] == ids  # strictly in submission order
    for request_id, request in zip(ids, requests, strict=True):
        assert opened.replies[request_id].request is request  # identity: nothing rebuilt or reused
    assert (
        opened.replies[ids[0]].value == opened.replies[ids[3]].value == expected.filtered
    )  # equal requests, equal replies


def test_without_an_open_project_the_requests_fail_with_the_standard_internal_error(harness: Harness) -> None:
    for request in (
        LoadRetrievalFilterOptions(),
        LoadFilteredCodeRetrieval(CodeId(new_id()), True, EMPTY_RETRIEVAL_FILTER),
    ):
        reply = harness.call(request)
        assert reply.value is None
        assert reply.error == ErrorInfo("internal", "INTERNAL", "no_open_project")


def test_reopening_a_project_serves_it_again(opened: Harness, expected: Expected) -> None:
    assert opened.call(CloseProject()).error is None
    assert opened.call(LoadRetrievalFilterOptions()).error == ErrorInfo("internal", "INTERNAL", "no_open_project")
    opened.open(expected.path)
    assert opened.call(LoadRetrievalFilterOptions()).value == expected.options


# --- one read transaction, never a write ------------------------------------------------------------------------


def test_both_requests_use_one_read_transaction_and_no_write_transaction(
    opened: Harness, expected: Expected, monkeypatch: pytest.MonkeyPatch
) -> None:
    store_type: Any = expected.store_type
    opened_reads: list[str] = []
    real_read = store_type.read

    def counting_read(self: Any) -> Any:
        opened_reads.append("read")
        return real_read(self)

    def refusing_transaction(self: Any) -> Any:
        raise AssertionError("a retrieval request must not open a write transaction")

    monkeypatch.setattr(store_type, "read", counting_read)
    monkeypatch.setattr(store_type, "transaction", refusing_transaction)
    assert opened.call(LoadRetrievalFilterOptions()).error is None
    assert opened_reads == ["read"]
    opened_reads.clear()
    assert opened.call(LoadFilteredCodeRetrieval(expected.codes["Raiz"], True, expected.criteria)).error is None
    assert opened_reads == ["read"]


def test_the_requests_leave_the_project_file_identical(opened: Harness, expected: Expected) -> None:
    import hashlib

    before = hashlib.sha256(expected.path.read_bytes()).hexdigest()
    opened.call(LoadRetrievalFilterOptions())
    opened.call(LoadFilteredCodeRetrieval(expected.codes["Raiz"], True, expected.criteria))
    assert hashlib.sha256(expected.path.read_bytes()).hexdigest() == before
