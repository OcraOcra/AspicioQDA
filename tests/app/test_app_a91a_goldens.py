"""A9.1a compatibility goldens: ``filter_documents``, ``document_filter_options`` and ``retrieve_by_code`` must keep
returning exactly what they returned before the shared document-filter reader was extracted.

``tests/app/golden/a9_1a_baseline.json`` was captured by ``tools/a91a_golden.py`` from the untouched Stage A7.6 code
(commit ``ab8bc04``). It is **never regenerated to make a test pass**: its two hashes are pinned below, so replacing
it needs a visible edit of this file, and a difference in any section is a behaviour change to investigate.

The world is rebuilt here from the same deterministic inputs (synthetic data only); ids are random, so both sides use
stable labels (see the tool's docstring). Each section is compared on its own so a failure names the case.
"""

import hashlib
import importlib.util
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

GOLDEN = Path(__file__).resolve().parent / "golden" / "a9_1a_baseline.json"
TOOL = Path(__file__).resolve().parents[2] / "tools" / "a91a_golden.py"

#: The commit whose code produced the golden, and the pinned hashes of what it holds.
BASELINE_COMMIT = "ab8bc047520c734f9b0e47245cacc9f1360cd12d"
PINNED_BODY_SHA256 = "6b94f5c55d29a1e7238914418da330218695fed3383469ff9fd3058ffb788709"
PINNED_INPUTS_SHA256 = "04448ffd5d5557c46aea693dd1ce430745e1898ee02a709db8be5b070a3093fc"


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


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


@pytest.fixture(scope="module")
def stored() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(GOLDEN.read_text(encoding="ascii"))
    return loaded


@pytest.fixture(scope="module")
def fresh(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    """The body of the golden recomputed now, from a freshly built synthetic project (about a second)."""
    tool = _load_tool()
    world = tool.build_world(tmp_path_factory.mktemp("a91a_world") / "world")
    try:
        body = tool.snapshot(world)
    finally:
        world.close()
    yield json.loads(json.dumps(body))  # the same round trip the stored file went through


# --- the golden file itself ----------------------------------------------------------------------------------------


def test_the_golden_file_is_the_pinned_baseline_capture(stored: dict[str, Any]) -> None:
    assert stored["schema"] == "a9-1a-golden/1"
    assert stored["captured_from_commit"] == BASELINE_COMMIT
    assert stored["body_sha256"] == PINNED_BODY_SHA256
    assert hashlib.sha256(_canonical(stored["body"]).encode("ascii")).hexdigest() == PINNED_BODY_SHA256
    assert stored["inputs_sha256"] == PINNED_INPUTS_SHA256


def test_the_deterministic_inputs_are_the_ones_the_golden_was_captured_from(stored: dict[str, Any]) -> None:
    tool = _load_tool()
    assert hashlib.sha256(_canonical(tool.inputs_spec()).encode("ascii")).hexdigest() == PINNED_INPUTS_SHA256


def test_the_golden_is_not_trivial(stored: dict[str, Any]) -> None:
    body = stored["body"]
    assert len(body["filters"]) >= 30 and len(body["filter_errors"]) >= 10 and len(body["retrieval"]) == 9
    assert sum(1 for r in body["filters"].values() if r["ok"]["document_ids"]) >= 20
    assert sum(1 for r in body["filters"].values() if not r["ok"]["document_ids"]) >= 5  # empty results
    assert {r["error"]["code"] for r in body["filter_errors"].values()} == {
        "CONSTRAINT_VIOLATION",
        "REFERENCE_NOT_FOUND",
    }
    assert body["retrieval"]["Raiz"]["subcodes"]["ok"]["total_quotations"] == 11
    assert body["retrieval_damaged"]["two_cycle"]["Raiz_subcodes"]["error"]["detail"]["reason"] == "code_hierarchy"


# --- the current code against the golden, section by section -------------------------------------------------------


def _names(section: str) -> list[str]:
    stored: dict[str, Any] = json.loads(GOLDEN.read_text(encoding="ascii"))
    return list(stored["body"][section])


@pytest.mark.parametrize("case", _names("filters"))
def test_filter_documents_equals_the_golden(case: str, stored: dict[str, Any], fresh: dict[str, Any]) -> None:
    assert fresh["filters"][case] == stored["body"]["filters"][case]


@pytest.mark.parametrize("case", _names("filter_errors"))
def test_filter_errors_equal_the_golden(case: str, stored: dict[str, Any], fresh: dict[str, Any]) -> None:
    assert fresh["filter_errors"][case] == stored["body"]["filter_errors"][case]


def test_the_filter_options_equal_the_golden(stored: dict[str, Any], fresh: dict[str, Any]) -> None:
    assert fresh["options"] == stored["body"]["options"]
    assert fresh["options_with_vanished_value"] == stored["body"]["options_with_vanished_value"]


@pytest.mark.parametrize("code", _names("retrieval"))
def test_retrieve_by_code_equals_the_golden_with_and_without_subcodes(
    code: str, stored: dict[str, Any], fresh: dict[str, Any]
) -> None:
    for part in ("direct", "subcodes", "coded_quotations"):
        assert fresh["retrieval"][code][part] == stored["body"]["retrieval"][code][part], part


def test_retrieval_on_a_damaged_hierarchy_equals_the_golden(stored: dict[str, Any], fresh: dict[str, Any]) -> None:
    assert fresh["retrieval_damaged"] == stored["body"]["retrieval_damaged"]


def test_nothing_is_missing_from_the_recomputed_body(stored: dict[str, Any], fresh: dict[str, Any]) -> None:
    assert set(fresh) == set(stored["body"])
    assert _canonical(fresh) == _canonical(stored["body"])
    assert hashlib.sha256(_canonical(fresh).encode("ascii")).hexdigest() == PINNED_BODY_SHA256
