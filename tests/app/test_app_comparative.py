"""Stage A11.2: ``retrieve_comparative`` and ``retrieve_comparative_in`` -- single-read comparative retrieval.

Synthetic data only. Expectations come from an **independent read-only SQL oracle** (``sqlite3.connect`` with
``mode=ro``): a recursive CTE for code descendants, ``EXISTS`` for document groups, ``EXISTS`` / ``NOT EXISTS`` for
attribute values and explicit "Sin valor", and plain SQL ``ORDER BY`` for canonical quotation order. The oracle imports
zero production filtering or retrieval functions. Every comparative slice is also checked field for field against
``retrieve_filtered`` for that single slice.
"""

import hashlib
import importlib.util
import random
import sqlite3
import sys
import time
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from aspicioqda.app.attributes import create_attribute, document_attributes, set_document_attributes
from aspicioqda.app.commands import apply_code, create_code, create_quotation, import_text_document
from aspicioqda.app.comparative import (
    ComparativeRetrieval,
    retrieve_comparative,
    retrieve_comparative_in,
)
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.queries import current_revision_text
from aspicioqda.app.retrieval import retrieval_filter_options, retrieve_filtered
from aspicioqda.app.session import ProjectSession, SessionOpened, session_store
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.comparative import (
    MAX_COMPARISON_SLICES,
    AttributeComparison,
    AttributeSliceSpec,
    ComparativeQuery,
    ComparisonAxis,
    GroupComparison,
)
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.errors import AppError, ErrorCode, IntegrityError, ValidationError
from aspicioqda.domain.ids import AttributeId, CodeId, DocumentGroupId, DocumentId, new_id
from aspicioqda.domain.retrieval_filter import RetrievalFilter
from aspicioqda.storage import repo
from aspicioqda.storage.integrity import check_full

TOOL = Path(__file__).resolve().parents[2] / "tools" / "a91a_golden.py"

SEED = 20_261_205
RANDOM_QUERIES = 300

NBSP = chr(0xA0)
ACUTE = chr(0x301)
EDUCATION = "Educaci" + chr(0xF3) + "n"
EDUCATION_NFD = unicodedata.normalize("NFD", EDUCATION)
TWENTY_EIGHT = "1234567890123456789012345678"
NEIGHBOUR = "1234567890123456789012345679"
ASTRAL = chr(0x1F600)
ZWJ_SEQUENCE = chr(0x1F469) + chr(0x200D) + chr(0x1F4BB)

POOLS: dict[str, list[str | None]] = {
    "Sector": [EDUCATION, EDUCATION_NFD, "Salud", "Salud" + NBSP, "Salud ", "salud", "Valor que nadie tiene", None],
    "Cifra": ["3.5", TWENTY_EIGHT, NEIGHBOUR, "-0.25", "10", "0.1", "99", None],
    "Fecha": ["2024-02-29", "2026-11-07", "2026-02-28", "2025-01-01", "1999-12-31", None],
    "Activo": ["true", "false", None],
}
HELD: dict[str, list[str]] = {
    "Sector": [EDUCATION, EDUCATION_NFD, "Salud", "Salud" + NBSP, "Salud ", "salud"],
    "Cifra": ["3.5", TWENTY_EIGHT, NEIGHBOUR, "-0.25", "0.1"],
    "Fecha": ["2024-02-29", "2026-11-07", "2026-02-28", "2025-01-01"],
    "Activo": ["true", "false"],
}


def _load_tool() -> ModuleType:
    name = "a91a_golden"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@dataclass
class World:
    """The A9.1a synthetic world extended with extra Unicode/leap-date documents, overlapping groups and values."""

    inner: Any
    documents: dict[str, DocumentId] = field(default_factory=dict)
    groups: dict[str, DocumentGroupId] = field(default_factory=dict)
    attributes: dict[str, AttributeId] = field(default_factory=dict)
    codes: dict[str, CodeId] = field(default_factory=dict)
    quotations: dict[str, Any] = field(default_factory=dict)

    @property
    def session(self) -> ProjectSession:
        session: ProjectSession = self.inner.session
        return session

    @property
    def path(self) -> Path:
        path: Path = self.inner.path
        return path

    def close(self) -> None:
        self.inner.close()


def build_world(folder: Path, *, seed: int = 11_205) -> World:
    tool = _load_tool()
    inner = tool.build_world(folder)
    world = World(
        inner,
        dict(inner.documents),
        dict(inner.groups),
        dict(inner.attributes),
        dict(inner.codes),
        dict(inner.quotations),
    )
    session = world.session
    rng = random.Random(seed)
    sources = folder / "fuentes"
    code_keys = [key for key in world.codes if key != "K"]
    for name in ("Siete", "Ocho", "Nueve", "Diez", "Once"):
        source = sources / f"{name}.txt"
        source.write_bytes(f"{name} {ASTRAL} {ZWJ_SEQUENCE} texto sintetico comparativo\n".encode())
        document = import_text_document(session, source, name=name).document_id
        world.documents[name] = document
        time.sleep(0.003)
        for start, end in ((0, 3), (4, 6), (7, 12)):
            quotation = create_quotation(session, document, start, end).quotation_id
            for key in rng.sample(code_keys, rng.randint(1, 3)):
                apply_code(session, quotation, world.codes[key])
    # Deterministic edge-case values on Siete..Once so directed cases always have non-empty hits:
    # Siete: trailing-space "Salud ", neighbour 28-digit decimal, leap date 2024-02-29, boolean false
    directed_values: dict[str, dict[str, str]] = {
        "Siete": {"Sector": "Salud ", "Cifra": NEIGHBOUR, "Fecha": "2024-02-29", "Activo": "false"},
        "Ocho": {"Sector": "salud", "Cifra": "0.1", "Fecha": "2025-01-01", "Activo": "true"},
        "Nueve": {"Sector": EDUCATION_NFD, "Cifra": TWENTY_EIGHT},
        "Diez": {"Fecha": "2024-02-29"},
    }
    for doc_name, mapping in directed_values.items():
        doc_id = world.documents[doc_name]
        current = document_attributes(session, doc_id).stored
        set_document_attributes(
            session,
            doc_id,
            expected_values=current,
            changes={world.attributes[attr]: value for attr, value in mapping.items()},
        )
    # Extra groups including a deterministic 3-way overlap on Tres and Cuatro
    everyone = list(world.documents)
    for number in (1, 2):
        group = create_document_group(session, f"Extra {number}")
        world.groups[f"Extra {number}"] = group
        time.sleep(0.003)
        members = [world.documents[d] for d in everyone if rng.random() < 0.45]
        if members:
            set_group_members(session, group, expected_members=(), members=members)
    triple = create_document_group(session, "Municipio C")
    world.groups["Municipio C"] = triple
    time.sleep(0.003)
    set_group_members(
        session,
        triple,
        expected_members=(),
        members=[world.documents["Tres"], world.documents["Cuatro"], world.documents["Siete"]],
    )
    return world


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    built = build_world(tmp_path_factory.mktemp("a112_world") / "world")
    yield built
    built.close()


@pytest.fixture
def fresh(tmp_path: Path) -> Iterator[World]:
    """Private synthetic project for tests that mutate, extend, or damage the database."""
    tool = _load_tool()
    inner = tool.build_world(tmp_path / "world")
    built = World(
        inner,
        dict(inner.documents),
        dict(inner.groups),
        dict(inner.attributes),
        dict(inner.codes),
        dict(inner.quotations),
    )
    yield built
    built.close()


# --- Independent read-only SQLite oracle (zero production filtering/retrieval imports) -----------------------------


def raw(path: Path, sql: str, parameters: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return [tuple(row) for row in conn.execute(sql, parameters).fetchall()]
    finally:
        conn.close()


@dataclass(frozen=True)
class ExpectedSlice:
    index: int
    group_id: str | None
    canonical_value: str | None
    is_missing: bool
    label: str
    documents_in_slice: list[str]
    documents_with_results: int
    quotations: list[str]
    matched: dict[str, set[str]]
    direct: set[str]


@dataclass(frozen=True)
class ExpectedComparative:
    code_id: str
    code_name: str
    is_codable: bool
    include_subcodes: bool
    axis: str
    attribute_id: str | None
    attribute_name: str | None
    attribute_type: str | None
    descendants: int
    documents_total: int
    unfiltered_total_quotations: int
    union_distinct_quotations: int
    sum_slice_quotations: int
    overlapping_documents: int
    overlapping_quotations: int
    document_names: list[tuple[str, str]]
    slices: list[ExpectedSlice]


def comparative_oracle(
    path: Path,
    code_id: str,
    include_subcodes: bool,
    *,
    group_ids: tuple[str, ...] | None = None,
    attribute_id: str | None = None,
    attribute_values: tuple[str | None, ...] | None = None,
) -> ExpectedComparative:
    """Independent SQLite read-only oracle for comparative retrieval."""
    assert (group_ids is not None) ^ (attribute_id is not None and attribute_values is not None)
    code_rows = raw(path, "SELECT name, is_codable FROM code WHERE id = ?", (code_id,))
    assert len(code_rows) == 1
    code_name, is_codable_int = str(code_rows[0][0]), int(code_rows[0][1])

    if include_subcodes:
        codes = [
            str(r[0])
            for r in raw(
                path,
                "WITH RECURSIVE sub(id) AS (SELECT ?1 UNION SELECT k.id FROM code k JOIN sub s ON k.parent_id = s.id)"
                " SELECT id FROM sub",
                (code_id,),
            )
        ]
    else:
        codes = [code_id]
    marks = ",".join("?" * len(codes))

    doc_rows = raw(path, "SELECT id, name FROM document ORDER BY created_at, id")
    document_names = [(str(r[0]), str(r[1])) for r in doc_rows]
    documents_total = len(document_names)

    unfiltered_total = int(
        raw(
            path,
            f"SELECT count(*) FROM quotation q WHERE EXISTS (SELECT 1 FROM coding c WHERE c.quotation_id = q.id"
            f" AND c.code_id IN ({marks}))",
            tuple(codes),
        )[0][0]
    )

    attr_name: str | None = None
    attr_type: str | None = None
    axis_name = "groups" if group_ids is not None else "attribute"
    slice_specs: list[tuple[str | None, str | None, bool, str, str, tuple[Any, ...]]] = []

    if group_ids is not None:
        for gid in group_ids:
            gname = str(raw(path, "SELECT name FROM document_group WHERE id = ?", (gid,))[0][0])
            where = "EXISTS (SELECT 1 FROM document_group_member m WHERE m.document_id = d.id AND m.group_id = ?)"
            slice_specs.append((gid, None, False, gname, where, (gid,)))
    else:
        assert attribute_id is not None and attribute_values is not None
        arow = raw(path, "SELECT name, value_type FROM attribute WHERE id = ?", (attribute_id,))[0]
        attr_name, attr_type = str(arow[0]), str(arow[1])
        for val in attribute_values:
            if val is None:
                where = (
                    "NOT EXISTS (SELECT 1 FROM document_attribute_value v"
                    " WHERE v.document_id = d.id AND v.attribute_id = ?)"
                )
                slice_specs.append((None, None, True, "", where, (attribute_id,)))
            else:
                where = (
                    "EXISTS (SELECT 1 FROM document_attribute_value v"
                    " WHERE v.document_id = d.id AND v.attribute_id = ? AND v.value = ?)"
                )
                slice_specs.append((None, val, False, val, where, (attribute_id, val)))

    slices: list[ExpectedSlice] = []
    doc_slice_counts: dict[str, int] = {}
    quot_slice_counts: dict[str, int] = {}

    for index, (slice_gid, slice_val, is_missing, label, where, params) in enumerate(slice_specs):
        in_slice = [
            str(r[0])
            for r in raw(path, f"SELECT d.id FROM document d WHERE {where} ORDER BY d.created_at, d.id", params)
        ]
        for doc_id in in_slice:
            doc_slice_counts[doc_id] = doc_slice_counts.get(doc_id, 0) + 1
        ordered = raw(
            path,
            "SELECT q.id, q.document_id FROM quotation q"
            f" WHERE q.document_id IN (SELECT d.id FROM document d WHERE {where})"
            f" AND EXISTS (SELECT 1 FROM coding c WHERE c.quotation_id = q.id AND c.code_id IN ({marks}))"
            " ORDER BY (SELECT created_at FROM document d WHERE d.id = q.document_id), q.document_id,"
            " q.start_cp, q.end_cp, q.id",
            (*params, *codes),
        )
        quotation_ids = [str(r[0]) for r in ordered]
        for qid in quotation_ids:
            quot_slice_counts[qid] = quot_slice_counts.get(qid, 0) + 1
        matched: dict[str, set[str]] = {}
        direct: set[str] = set()
        if quotation_ids:
            q_marks = ",".join("?" * len(quotation_ids))
            for coding_id, quotation_id, applied in raw(
                path,
                f"SELECT id, quotation_id, code_id FROM coding"
                f" WHERE code_id IN ({marks}) AND quotation_id IN ({q_marks})",
                (*codes, *quotation_ids),
            ):
                matched.setdefault(str(quotation_id), set()).add(str(coding_id))
                if str(applied) == code_id:
                    direct.add(str(quotation_id))
        slices.append(
            ExpectedSlice(
                index=index,
                group_id=slice_gid,
                canonical_value=slice_val,
                is_missing=is_missing,
                label=label,
                documents_in_slice=in_slice,
                documents_with_results=len({str(r[1]) for r in ordered}),
                quotations=quotation_ids,
                matched=matched,
                direct=direct,
            )
        )

    return ExpectedComparative(
        code_id=code_id,
        code_name=code_name,
        is_codable=bool(is_codable_int),
        include_subcodes=include_subcodes,
        axis=axis_name,
        attribute_id=attribute_id,
        attribute_name=attr_name,
        attribute_type=attr_type,
        descendants=len(codes) - 1,
        documents_total=documents_total,
        unfiltered_total_quotations=unfiltered_total,
        union_distinct_quotations=len(quot_slice_counts),
        sum_slice_quotations=sum(len(s.quotations) for s in slices),
        overlapping_documents=sum(1 for c in doc_slice_counts.values() if c >= 2),
        overlapping_quotations=sum(1 for c in quot_slice_counts.values() if c >= 2),
        document_names=document_names,
        slices=slices,
    )


def single_slice_filter(query: ComparativeQuery, slice_index: int) -> RetrievalFilter:
    """Equivalent single-slice ``RetrievalFilter`` for parity verification against ``retrieve_filtered``."""
    axis = query.axis
    if isinstance(axis, GroupComparison):
        return RetrievalFilter(documents=DocumentFilter(frozenset({axis.group_ids[slice_index]})))
    spec = axis.slices[slice_index]
    if spec.value is None:
        condition = AttributeCondition(axis.attribute_id, frozenset(), include_missing=True)
    else:
        condition = AttributeCondition(axis.attribute_id, frozenset({spec.value}), include_missing=False)
    return RetrievalFilter(documents=DocumentFilter(conditions=(condition,)))


def run_and_verify(
    world: World, query: ComparativeQuery, *, check_filtered_parity: bool = True
) -> tuple[ComparativeRetrieval, ExpectedComparative]:
    """Run ``retrieve_comparative`` and check every field against BOTH the SQL oracle and ``retrieve_filtered``."""
    found = retrieve_comparative(world.session, query)
    axis = query.axis
    if isinstance(axis, GroupComparison):
        expected = comparative_oracle(world.path, query.code_id, query.include_subcodes, group_ids=axis.group_ids)
    else:
        expected = comparative_oracle(
            world.path,
            query.code_id,
            query.include_subcodes,
            attribute_id=axis.attribute_id,
            attribute_values=tuple(s.value for s in axis.slices),
        )

    assert found.query == query
    assert found.code_id == expected.code_id
    assert found.code_name == expected.code_name
    assert found.is_codable == expected.is_codable
    assert found.include_subcodes == expected.include_subcodes
    assert found.axis.value == expected.axis
    assert found.attribute_id == expected.attribute_id
    assert found.attribute_name == expected.attribute_name
    assert (None if found.attribute_type is None else found.attribute_type.value) == expected.attribute_type
    assert found.documents_total == expected.documents_total
    assert found.unfiltered_total_quotations == expected.unfiltered_total_quotations
    assert found.union_distinct_quotations == expected.union_distinct_quotations
    assert found.sum_slice_quotations == expected.sum_slice_quotations
    assert found.overlapping_documents == expected.overlapping_documents
    assert found.overlapping_quotations == expected.overlapping_quotations
    assert [(d.document_id, d.name) for d in found.document_names] == expected.document_names
    assert len(found.slices) == len(expected.slices) == query.slice_count

    if found.axis is ComparisonAxis.ATTRIBUTE:
        assert found.overlapping_documents == 0
        assert found.overlapping_quotations == 0
        assert found.union_distinct_quotations == found.sum_slice_quotations

    for got_slice, exp_slice in zip(found.slices, expected.slices, strict=True):
        assert got_slice.index == exp_slice.index
        assert got_slice.group_id == exp_slice.group_id
        assert got_slice.canonical_value == exp_slice.canonical_value
        assert got_slice.is_missing == exp_slice.is_missing
        assert got_slice.label == exp_slice.label
        assert got_slice.documents_in_slice == len(exp_slice.documents_in_slice)
        assert got_slice.documents_with_results == exp_slice.documents_with_results
        ret = got_slice.retrieval
        assert ret.code_id == expected.code_id
        assert ret.code_name == expected.code_name
        assert ret.is_codable == expected.is_codable
        assert ret.include_subcodes == expected.include_subcodes
        assert [r.view.quotation_id for r in ret.quotations] == exp_slice.quotations
        assert ret.total_quotations == len(exp_slice.quotations)
        assert ret.direct_quotations == len(exp_slice.direct)
        assert ret.subcode_only_quotations == len(exp_slice.quotations) - len(exp_slice.direct)
        assert ret.matching_codings == sum(len(v) for v in exp_slice.matched.values())
        assert ret.descendant_codes == expected.descendants
        for item in ret.quotations:
            wanted = exp_slice.matched[item.view.quotation_id]
            assert {m.coding_id for m in item.matched} == wanted and len(item.matched) == len(wanted)
            stored_codings = {
                str(r[0])
                for r in raw(world.path, "SELECT id FROM coding WHERE quotation_id = ?", (item.view.quotation_id,))
            }
            assert {c.coding_id for c in item.view.codings} == stored_codings
        if check_filtered_parity:
            filtered = retrieve_filtered(
                world.session, query.code_id, query.include_subcodes, single_slice_filter(query, got_slice.index)
            )
            assert got_slice.retrieval == filtered.retrieval
            assert got_slice.documents_in_slice == filtered.documents_in_scope
            assert got_slice.documents_with_results == filtered.documents_with_results
            assert found.documents_total == filtered.documents_total
            assert found.unfiltered_total_quotations == filtered.unfiltered_total_quotations

    return found, expected


def refusal(call: Callable[[], object]) -> ValidationError:
    with pytest.raises(ValidationError) as caught:
        call()
    return caught.value


# --- 1. Directed edge cases (overlap, empty, Unicode, decimals, leap dates, boolean, category, historical) --------


def test_multi_group_overlap_preserves_every_slice_without_silent_deduplication(world: World) -> None:
    """Two-way overlap: Tres belongs to both Municipio A and Municipio B and MUST appear in both slices."""
    q_ab = ComparativeQuery(
        world.codes["Raiz"],
        True,
        GroupComparison((world.groups["Municipio A"], world.groups["Municipio B"])),
    )
    found, _exp = run_and_verify(world, q_ab)
    assert found.axis is ComparisonAxis.GROUPS
    assert found.attribute_id is None and found.attribute_name is None and found.attribute_type is None
    assert found.document_names == retrieval_filter_options(world.session).documents
    assert [s.label for s in found.slices] == ["Municipio A", "Municipio B"]
    tres = world.documents["Tres"]
    in_a = [r.view.quotation_id for r in found.slices[0].retrieval.quotations if r.view.document_id == tres]
    in_b = [r.view.quotation_id for r in found.slices[1].retrieval.quotations if r.view.document_id == tres]
    assert in_a and in_a == in_b  # zero silent deduplication across slices
    assert found.overlapping_documents == 1
    assert found.overlapping_quotations == len(in_a)
    assert found.sum_slice_quotations == found.union_distinct_quotations + len(in_a)

    # Caller slice order is strictly preserved
    q_ba = ComparativeQuery(
        world.codes["Raiz"],
        True,
        GroupComparison((world.groups["Municipio B"], world.groups["Municipio A"])),
    )
    rev, _ = run_and_verify(world, q_ba)
    assert [s.label for s in rev.slices] == ["Municipio B", "Municipio A"]
    assert rev.slices[0].retrieval == found.slices[1].retrieval
    assert rev.slices[1].retrieval == found.slices[0].retrieval
    assert rev.overlapping_documents == found.overlapping_documents
    assert rev.overlapping_quotations == found.overlapping_quotations


def test_three_way_group_overlap_counts_distinct_overlapping_documents_and_quotations(world: World) -> None:
    """A document in 3 slices counts ONCE in overlapping_documents and each of its quotations counts ONCE in
    overlapping_quotations, while contributing 3x to sum_slice_quotations."""
    query = ComparativeQuery(
        world.codes["Raiz"],
        True,
        GroupComparison(
            (world.groups["Municipio A"], world.groups["Municipio B"], world.groups["Municipio C"]),
        ),
    )
    found, _ = run_and_verify(world, query)
    # Tres is in A, B, C (3 slices); Cuatro is in B, C (2 slices, 0 quotations).
    assert found.overlapping_documents == 2
    tres_qs = [
        r.view.quotation_id
        for r in found.slices[0].retrieval.quotations
        if r.view.document_id == world.documents["Tres"]
    ]
    assert len(tres_qs) >= 1
    assert found.overlapping_quotations == len(tres_qs)
    assert found.sum_slice_quotations - found.union_distinct_quotations == 2 * len(tres_qs)


def test_overlapping_document_without_quotations_counts_in_overlapping_documents_not_quotations(fresh: World) -> None:
    """Cuatro has zero quotations: two groups give overlapping_documents == 1 and overlapping_quotations == 0."""
    g1 = create_document_group(fresh.session, "Solo Cuatro 1")
    g2 = create_document_group(fresh.session, "Solo Cuatro 2")
    set_group_members(fresh.session, g1, expected_members=(), members=[fresh.documents["Cuatro"]])
    set_group_members(fresh.session, g2, expected_members=(), members=[fresh.documents["Cuatro"]])
    query = ComparativeQuery(fresh.codes["Raiz"], True, GroupComparison((g1, g2)))
    found, _ = run_and_verify(fresh, query)
    assert found.overlapping_documents == 1
    assert found.overlapping_quotations == 0
    assert found.union_distinct_quotations == 0
    assert found.sum_slice_quotations == 0
    assert found.unfiltered_total_quotations > 0  # never falls back to unfiltered


def test_empty_groups_and_vanished_canonical_values_are_valid_zero_match_slices(world: World) -> None:
    # Group axis with an empty group alongside a populated group
    g_query = ComparativeQuery(
        world.codes["Raiz"],
        True,
        GroupComparison((world.groups["Sin miembros"], world.groups["Municipio A"])),
    )
    g_res, _ = run_and_verify(world, g_query)
    assert g_res.slices[0].documents_in_slice == 0
    assert g_res.slices[0].documents_with_results == 0
    assert g_res.slices[0].retrieval.total_quotations == 0
    assert g_res.slices[0].retrieval.descendant_codes == g_res.slices[1].retrieval.descendant_codes
    assert g_res.unfiltered_total_quotations > 0

    # Attribute axis with a vanished canonical value alongside a held value and Sin valor
    a_query = ComparativeQuery(
        world.codes["Raiz"],
        True,
        AttributeComparison(
            world.attributes["Sector"],
            (
                AttributeSliceSpec("Valor que nadie tiene"),
                AttributeSliceSpec("Salud"),
                AttributeSliceSpec(None),
            ),
        ),
    )
    a_res, _ = run_and_verify(world, a_query)
    assert a_res.slices[0].documents_in_slice == 0
    assert a_res.slices[0].retrieval.total_quotations == 0
    assert a_res.slices[0].label == "Valor que nadie tiene"
    assert (
        a_res.slices[2].is_missing is True and a_res.slices[2].canonical_value is None and a_res.slices[2].label == ""
    )


def test_unicode_attribute_slices_and_verbatim_quotation_snapshots(world: World) -> None:
    """NFC vs NFD, NBSP vs trailing space vs lowercase, astral emoji, ZWJ, and split grapheme clusters."""
    query = ComparativeQuery(
        world.codes["Raiz"],
        True,
        AttributeComparison(
            world.attributes["Sector"],
            (
                AttributeSliceSpec(EDUCATION),
                AttributeSliceSpec(EDUCATION_NFD),
                AttributeSliceSpec("Salud"),
                AttributeSliceSpec("Salud" + NBSP),
                AttributeSliceSpec("Salud "),
                AttributeSliceSpec("salud"),
                AttributeSliceSpec(None),
            ),
        ),
    )
    found, _ = run_and_verify(world, query)
    assert found.axis is ComparisonAxis.ATTRIBUTE
    assert found.attribute_id == world.attributes["Sector"]
    assert found.attribute_name == "Sector"
    assert found.attribute_type is AttributeType.TEXT
    assert [s.label for s in found.slices] == [
        EDUCATION,
        EDUCATION_NFD,
        "Salud",
        "Salud" + NBSP,
        "Salud ",
        "salud",
        "",
    ]
    # NFC ("Uno") and NFD ("Dos", "Nueve") are strictly disjoint
    assert found.slices[0].documents_in_slice >= 1 and found.slices[1].documents_in_slice >= 1
    assert found.slices[3].documents_in_slice >= 1  # Seis has "Salud\u00a0"
    assert found.slices[4].documents_in_slice >= 1  # Siete has "Salud "
    assert found.slices[5].documents_in_slice >= 1  # Ocho has "salud"
    # Verify verbatim astral emoji and split grapheme cluster snapshots on Uno (slice 0, NFC Educacion)
    uno_snaps = {r.view.quotation_id: r.view.text_snapshot for r in found.slices[0].retrieval.quotations}
    assert uno_snaps[world.quotations["b"]] == ASTRAL
    assert uno_snaps[world.quotations["d"]] == "cafe" + ACUTE
    assert uno_snaps[world.quotations["e"]] == "cafe"  # split cluster stored verbatim
    # Verify ZWJ sequence snapshot under non-codable category K with subcodes
    k_query = ComparativeQuery(
        world.codes["K"],
        True,
        AttributeComparison(
            world.attributes["Sector"],
            (AttributeSliceSpec(EDUCATION), AttributeSliceSpec("Salud")),
        ),
    )
    k_found, _ = run_and_verify(world, k_query)
    k_snaps = {r.view.quotation_id: r.view.text_snapshot for r in k_found.slices[0].retrieval.quotations}
    assert k_snaps[world.quotations["f"]] == ZWJ_SEQUENCE[0]


def test_twenty_eight_digit_decimals_leap_dates_and_boolean_false_vs_missing(world: World) -> None:
    # 28-digit canonical decimals (neighbouring integers that IEEE-754 float64 would conflate)
    num_query = ComparativeQuery(
        world.codes["Raiz"],
        True,
        AttributeComparison(
            world.attributes["Cifra"],
            (
                AttributeSliceSpec(TWENTY_EIGHT),
                AttributeSliceSpec(NEIGHBOUR),
                AttributeSliceSpec("3.5"),
                AttributeSliceSpec("-0.25"),
                AttributeSliceSpec(None),
            ),
        ),
    )
    num_res, _ = run_and_verify(world, num_query)
    assert num_res.attribute_type is AttributeType.NUMBER
    assert num_res.slices[0].documents_in_slice >= 1 and num_res.slices[1].documents_in_slice >= 1
    assert num_res.overlapping_documents == 0 and num_res.overlapping_quotations == 0

    # Leap date 2024-02-29 vs non-leap 2026-02-28 vs Sin valor
    date_query = ComparativeQuery(
        world.codes["Raiz"],
        True,
        AttributeComparison(
            world.attributes["Fecha"],
            (
                AttributeSliceSpec("2024-02-29"),
                AttributeSliceSpec("2026-02-28"),
                AttributeSliceSpec("2026-11-07"),
                AttributeSliceSpec(None),
            ),
        ),
    )
    date_res, _ = run_and_verify(world, date_query)
    assert date_res.attribute_type is AttributeType.DATE
    assert date_res.slices[0].documents_in_slice >= 2  # Siete & Diez

    # Boolean 'false' vs 'true' vs Sin valor (None)
    bool_query = ComparativeQuery(
        world.codes["Raiz"],
        True,
        AttributeComparison(
            world.attributes["Activo"],
            (AttributeSliceSpec("true"), AttributeSliceSpec("false"), AttributeSliceSpec(None)),
        ),
    )
    bool_res, _ = run_and_verify(world, bool_query)
    assert bool_res.attribute_type is AttributeType.BOOLEAN
    assert all(s.documents_in_slice >= 1 for s in bool_res.slices)
    assert bool_res.slices[1].canonical_value == "false" and not bool_res.slices[1].is_missing
    assert bool_res.slices[1].label == "false"
    assert bool_res.slices[2].canonical_value is None and bool_res.slices[2].is_missing
    assert bool_res.slices[2].label == ""


def test_non_codable_category_code_with_and_without_subcodes(world: World) -> None:
    axis = GroupComparison((world.groups["Municipio A"], world.groups["Municipio B"]))
    direct, _ = run_and_verify(world, ComparativeQuery(world.codes["K"], False, axis))
    assert not direct.is_codable and not direct.include_subcodes
    assert direct.unfiltered_total_quotations == 0
    assert all(s.retrieval.total_quotations == 0 and s.retrieval.descendant_codes == 0 for s in direct.slices)

    with_sub, _ = run_and_verify(world, ComparativeQuery(world.codes["K"], True, axis))
    assert not with_sub.is_codable and with_sub.include_subcodes
    assert with_sub.unfiltered_total_quotations > 0
    assert with_sub.slices[0].retrieval.total_quotations > 0
    assert with_sub.slices[0].retrieval.direct_quotations == 0
    assert with_sub.slices[0].retrieval.subcode_only_quotations == with_sub.slices[0].retrieval.total_quotations
    assert all(s.retrieval.descendant_codes == 2 for s in with_sub.slices)


def test_historical_revision_quotations_are_preserved_as_stored_across_slices(fresh: World) -> None:
    """A quotation anchored to seq=1 stays returned verbatim after seq=2 is appended to the document."""
    doc_uno = fresh.documents["Uno"]
    old_q_id = fresh.quotations["a"]
    old_rev = current_revision_text(fresh.session, doc_uno).revision_id
    path = fresh.path
    fresh.close()

    columns = (
        "document_id, original_bytes, original_sha256, original_filename, source_format, extractor_version,"
        " encoding, had_bom, eol_style, text, text_sha256, cp_length, nfc_stable, created_at"
    )
    new_rev = "0b4f6c1e-2d3a-4b5c-8d9e-bbbbbbbbbbbb"
    conn = sqlite3.connect(path, isolation_level=None)
    try:
        conn.execute(
            f"INSERT INTO source_revision (id, seq, {columns}) SELECT ?, 2, {columns}"
            " FROM source_revision WHERE document_id = ? AND seq = 1",
            (new_rev, doc_uno),
        )
    finally:
        conn.close()

    reopened = ProjectSession.open(path)
    assert isinstance(reopened, SessionOpened)
    fresh.inner.session = reopened.session
    assert current_revision_text(fresh.session, doc_uno).seq == 2
    new_q = create_quotation(fresh.session, doc_uno, 0, 3).quotation_id
    apply_code(fresh.session, new_q, fresh.codes["Raiz"])

    for query in (
        ComparativeQuery(
            fresh.codes["Raiz"],
            False,
            GroupComparison((fresh.groups["Municipio A"], fresh.groups["Municipio B"])),
        ),
        ComparativeQuery(
            fresh.codes["Raiz"],
            False,
            AttributeComparison(
                fresh.attributes["Sector"],
                (AttributeSliceSpec(EDUCATION), AttributeSliceSpec("Salud")),
            ),
        ),
    ):
        found, _ = run_and_verify(fresh, query)
        by_q = {r.view.quotation_id: r.view for r in found.slices[0].retrieval.quotations}
        assert old_q_id in by_q and new_q in by_q
        assert by_q[old_q_id].revision_id == old_rev  # historical revision preserved untouched
        assert by_q[new_q].revision_id == new_rev


def test_retrieve_comparative_in_matches_retrieve_comparative_and_dtos_are_immutable(world: World) -> None:
    query = ComparativeQuery(
        world.codes["Raiz"],
        True,
        GroupComparison((world.groups["Municipio A"], world.groups["Municipio B"])),
    )
    direct = retrieve_comparative(world.session, query)
    store, _author = session_store(world.session)
    with store.read() as read:
        inside = retrieve_comparative_in(read, query)
    assert inside == direct

    with pytest.raises(AttributeError):
        direct.documents_total = 0  # type: ignore[misc]
    with pytest.raises(AttributeError):
        direct.extra = 1  # type: ignore[attr-defined]
    with pytest.raises(AttributeError):
        direct.slices[0].label = "x"  # type: ignore[misc]
    with pytest.raises(AttributeError):
        direct.slices[0].extra = 1  # type: ignore[attr-defined]


# --- 2. Seeded randomized campaign (>= 250 queries) against SQL oracle & retrieve_filtered ------------------------


def test_three_hundred_seeded_comparative_queries_equal_sql_oracle_and_retrieve_filtered(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    rng = random.Random(SEED)
    code_keys = list(world.codes)
    group_keys = list(world.groups)
    attr_keys = list(world.attributes)
    held = {
        name: {
            str(r[0])
            for r in raw(world.path, "SELECT value FROM document_attribute_value WHERE attribute_id = ?", (attr_id,))
        }
        for name, attr_id in world.attributes.items()
    }
    before = hashlib.sha256(world.path.read_bytes()).hexdigest()
    coverage: dict[str, int] = {}

    def note(name: str, condition: object = True) -> None:
        coverage[name] = coverage.get(name, 0) + int(bool(condition))

    for _ in range(RANDOM_QUERIES):
        code_key = rng.choice(code_keys)
        include = rng.random() < 0.5
        if rng.random() < 0.5:
            k = rng.randint(2, len(group_keys))
            picked_groups = tuple(world.groups[g] for g in rng.sample(group_keys, k))
            query = ComparativeQuery(world.codes[code_key], include, GroupComparison(picked_groups))
            attr_name = None
            picked_vals: list[str | None] = []
        else:
            attr_name = rng.choice(attr_keys)
            pool = POOLS[attr_name]
            k = rng.randint(2, min(6, len(pool)))
            picked_vals = rng.sample(pool, k)
            query = ComparativeQuery(
                world.codes[code_key],
                include,
                AttributeComparison(world.attributes[attr_name], tuple(AttributeSliceSpec(v) for v in picked_vals)),
            )

        found, _ = run_and_verify(world, query, check_filtered_parity=True)
        note("queries")
        note("subcodes_on", include)
        note("subcodes_off", not include)
        note("groups_axis", found.axis is ComparisonAxis.GROUPS)
        note("attribute_axis", found.axis is ComparisonAxis.ATTRIBUTE)
        note("non_empty_union", found.union_distinct_quotations > 0)
        note("empty_union", found.union_distinct_quotations == 0)
        note("has_empty_slice", any(s.retrieval.total_quotations == 0 for s in found.slices))
        note("overlapping_groups", found.overlapping_documents > 0)
        note("overlapping_quotations", found.overlapping_quotations > 0)
        note("missing_slice", any(s.is_missing for s in found.slices))
        note("multi_matched_quotation", any(len(r.matched) >= 2 for s in found.slices for r in s.retrieval.quotations))
        note("subcode_only_slice", any(s.retrieval.subcode_only_quotations > 0 for s in found.slices))
        if attr_name is not None:
            note(f"attr_{attr_name.lower()}")
            note("boolean_false_slice", attr_name == "Activo" and "false" in picked_vals)
            note("nfc_slice", attr_name == "Sector" and EDUCATION in picked_vals)
            note("nfd_slice", attr_name == "Sector" and EDUCATION_NFD in picked_vals)
            note("whitespace_slice", attr_name == "Sector" and bool({"Salud" + NBSP, "Salud "} & set(picked_vals)))
            note("vanished_slice", any(v is not None and v not in held[attr_name] for v in picked_vals))

    assert hashlib.sha256(world.path.read_bytes()).hexdigest() == before
    store, _author = session_store(world.session)
    report = check_full(store)
    assert report.is_clean and report.complete, report.violations
    with capsys.disabled():
        print(f"\nA11.2 campaign seed={SEED} coverage={dict(sorted(coverage.items()))}")

    assert coverage["queries"] == RANDOM_QUERIES >= 250
    for key in (
        "subcodes_on",
        "subcodes_off",
        "groups_axis",
        "attribute_axis",
        "non_empty_union",
        "empty_union",
        "has_empty_slice",
        "overlapping_groups",
        "overlapping_quotations",
        "missing_slice",
        "multi_matched_quotation",
        "subcode_only_slice",
        "attr_sector",
        "attr_cifra",
        "attr_fecha",
        "attr_activo",
        "boolean_false_slice",
        "nfc_slice",
        "nfd_slice",
        "whitespace_slice",
        "vanished_slice",
    ):
        assert coverage[key] >= 10, (key, coverage)


# --- 3. Damaged hierarchy, error precedence & privacy sentinels ---------------------------------------------------


def damage(path: Path, statements: list[tuple[str, tuple[Any, ...]]]) -> None:
    conn = sqlite3.connect(path, isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        for sql, parameters in statements:
            conn.execute(sql, parameters)
    finally:
        conn.close()


SHAPES = ["two_cycle", "three_cycle", "below_a_category", "missing_parent", "orphan_subtree"]


def damage_shape(world: World, shape: str) -> None:
    c = world.codes
    update = "UPDATE code SET parent_id = ? WHERE id = ?"
    by_shape: dict[str, list[tuple[str, tuple[Any, ...]]]] = {
        "two_cycle": [(update, (c["N"], c["A"]))],
        "three_cycle": [(update, (c["N"], c["Raiz"]))],
        "below_a_category": [(update, (c["I2"], c["K"]))],
        "missing_parent": [(update, (new_id(), c["B"]))],
        "orphan_subtree": [(update, (new_id(), c["A"]))],
    }
    damage(world.path, by_shape[shape])


@pytest.mark.parametrize("shape", SHAPES)
def test_damaged_hierarchy_fails_closed_with_subcodes_and_is_unaffected_without_subcodes(
    fresh: World, shape: str
) -> None:
    damage_shape(fresh, shape)
    group_axis = GroupComparison((fresh.groups["Municipio A"], fresh.groups["Municipio B"]))
    attr_axis = AttributeComparison(
        fresh.attributes["Sector"],
        (AttributeSliceSpec(EDUCATION), AttributeSliceSpec("Salud")),
    )
    before = hashlib.sha256(fresh.path.read_bytes()).hexdigest()
    rows = raw(fresh.path, "SELECT * FROM code ORDER BY id")

    for selected in ("S", "Raiz", "B"):
        for axis in (group_axis, attr_axis):
            with pytest.raises(IntegrityError) as caught:
                retrieve_comparative(fresh.session, ComparativeQuery(fresh.codes[selected], True, axis))
            assert caught.value.code is ErrorCode.INVALID_STORED_RECORD
            assert caught.value.detail == {"entity": "code", "reason": "code_hierarchy"}
            assert 1 <= len(caught.value.entity_ids) <= 20

    assert raw(fresh.path, "SELECT * FROM code ORDER BY id") == rows
    assert hashlib.sha256(fresh.path.read_bytes()).hexdigest() == before

    # Without subcodes, the full code hierarchy is NOT read and both axes still match the SQL oracle
    for key in fresh.codes:
        run_and_verify(fresh, ComparativeQuery(fresh.codes[key], False, group_axis))
        run_and_verify(fresh, ComparativeQuery(fresh.codes[key], False, attr_axis))


class _QuerySubclass(ComparativeQuery):
    pass


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "query",
        {},
        object(),
        RetrievalFilter(),
        GroupComparison((DocumentGroupId(new_id()), DocumentGroupId(new_id()))),
    ],
)
def test_non_comparative_query_is_refused_before_opening_any_read(
    world: World, monkeypatch: pytest.MonkeyPatch, bad: Any
) -> None:
    store, _author = session_store(world.session)
    opened: list[str] = []
    monkeypatch.setattr(type(store), "read", lambda self: opened.append("read"))
    error = refusal(lambda: retrieve_comparative(world.session, bad))
    assert error.code is ErrorCode.CONSTRAINT_VIOLATION
    assert error.detail == {"field": "comparative_query", "reason": "query_type"}
    assert opened == []


def test_comparative_query_subclass_is_refused_before_read_and_in_reader(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub = _QuerySubclass(
        world.codes["Raiz"],
        False,
        GroupComparison((world.groups["Municipio A"], world.groups["Municipio B"])),
    )
    store, _author = session_store(world.session)
    opened: list[str] = []
    real_read = type(store).read
    monkeypatch.setattr(type(store), "read", lambda self: opened.append("read"))
    error = refusal(lambda: retrieve_comparative(world.session, sub))
    assert error.detail == {"field": "comparative_query", "reason": "query_type"} and opened == []

    monkeypatch.setattr(type(store), "read", real_read)
    with store.read() as read:
        in_err = refusal(lambda: retrieve_comparative_in(read, sub))
    assert in_err.detail == {"field": "comparative_query", "reason": "query_type"}


def test_deterministic_error_precedence_code_then_axis_then_values_then_hierarchy(fresh: World) -> None:
    damage_shape(fresh, "two_cycle")
    unknown_code = CodeId(new_id())
    g_low, g_high = sorted((DocumentGroupId(new_id()), DocumentGroupId(new_id())))
    unknown_attr = AttributeId(new_id())

    # 1. Unknown code beats unknown group, unknown attribute, non-canonical value, and damaged hierarchy
    err = refusal(
        lambda: retrieve_comparative(
            fresh.session, ComparativeQuery(unknown_code, True, GroupComparison((g_high, g_low)))
        )
    )
    assert err.code is ErrorCode.REFERENCE_NOT_FOUND
    assert err.entity_ids == (unknown_code,) and err.detail == {"entity": "code"}

    err = refusal(
        lambda: retrieve_comparative(
            fresh.session,
            ComparativeQuery(
                unknown_code,
                True,
                AttributeComparison(unknown_attr, (AttributeSliceSpec("1.50"), AttributeSliceSpec(None))),
            ),
        )
    )
    assert err.code is ErrorCode.REFERENCE_NOT_FOUND and err.entity_ids == (unknown_code,)

    # 2. Unknown group beats damaged hierarchy, reported in deterministic sorted ID order
    err = refusal(
        lambda: retrieve_comparative(
            fresh.session,
            ComparativeQuery(fresh.codes["Raiz"], True, GroupComparison((g_high, fresh.groups["Municipio A"], g_low))),
        )
    )
    assert err.code is ErrorCode.REFERENCE_NOT_FOUND
    assert err.entity_ids == (g_low,)
    assert err.detail == {"entity": "document_group", "reason": "unknown"}

    # 3. Unknown attribute beats non-canonical value and damaged hierarchy
    err = refusal(
        lambda: retrieve_comparative(
            fresh.session,
            ComparativeQuery(
                fresh.codes["Raiz"],
                True,
                AttributeComparison(unknown_attr, (AttributeSliceSpec("1.50"), AttributeSliceSpec("bad"))),
            ),
        )
    )
    assert err.code is ErrorCode.REFERENCE_NOT_FOUND
    assert err.entity_ids == (unknown_attr,)
    assert err.detail == {"entity": "attribute", "reason": "unknown"}

    # 4. Non-canonical attribute value beats damaged hierarchy, checked in sorted canonical string order
    # "1.50" < "9e2" lexicographically: order independent of caller slice order
    q1 = ComparativeQuery(
        fresh.codes["Raiz"],
        True,
        AttributeComparison(fresh.attributes["Cifra"], (AttributeSliceSpec("9e2"), AttributeSliceSpec("1.50"))),
    )
    q2 = ComparativeQuery(
        fresh.codes["Raiz"],
        True,
        AttributeComparison(fresh.attributes["Cifra"], (AttributeSliceSpec("1.50"), AttributeSliceSpec("9e2"))),
    )
    err1 = refusal(lambda: retrieve_comparative(fresh.session, q1))
    err2 = refusal(lambda: retrieve_comparative(fresh.session, q2))
    assert err1.code is ErrorCode.CONSTRAINT_VIOLATION and err1.entity_ids == (fresh.attributes["Cifra"],)
    assert err1.detail == err2.detail == {"field": "comparison_value", "reason": "not_canonical_number"}

    # 5. Valid code + valid axis + valid canonical values -> damaged hierarchy fires ONLY when include_subcodes=True
    valid_group = ComparativeQuery(
        fresh.codes["Raiz"], True, GroupComparison((fresh.groups["Municipio A"], fresh.groups["Municipio B"]))
    )
    with pytest.raises(IntegrityError) as caught:
        retrieve_comparative(fresh.session, valid_group)
    assert caught.value.detail == {"entity": "code", "reason": "code_hierarchy"}

    valid_direct = ComparativeQuery(
        fresh.codes["Raiz"], False, GroupComparison((fresh.groups["Municipio A"], fresh.groups["Municipio B"]))
    )
    assert retrieve_comparative(fresh.session, valid_direct).code_name == "Raiz"


def test_errors_are_strictly_content_free_and_never_leak_sentinels(fresh: World) -> None:
    """PRIVACY_SECURITY P3: entity names and user values never appear in any error text or metadata."""
    sentinels = [
        "SENTINEL_CODE_SECRET_991",
        "SENTINEL_GROUP_SECRET_992",
        "SENTINEL_ATTR_SECRET_993",
        "SENTINEL_VAL_SECRET_994",
    ]
    secret_code = create_code(fresh.session, sentinels[0])
    secret_group = create_document_group(fresh.session, sentinels[1])
    secret_attr = create_attribute(fresh.session, sentinels[2], AttributeType.NUMBER)

    errors: list[AppError] = []
    # Unknown code
    errors.append(
        refusal(
            lambda: retrieve_comparative(
                fresh.session,
                ComparativeQuery(CodeId(new_id()), False, GroupComparison((secret_group, fresh.groups["Municipio A"]))),
            )
        )
    )
    # Unknown group
    errors.append(
        refusal(
            lambda: retrieve_comparative(
                fresh.session,
                ComparativeQuery(secret_code, False, GroupComparison((secret_group, DocumentGroupId(new_id())))),
            )
        )
    )
    # Unknown attribute with sentinel slice value
    errors.append(
        refusal(
            lambda: retrieve_comparative(
                fresh.session,
                ComparativeQuery(
                    secret_code,
                    False,
                    AttributeComparison(
                        AttributeId(new_id()),
                        (AttributeSliceSpec(sentinels[3]), AttributeSliceSpec(None)),
                    ),
                ),
            )
        )
    )
    # Non-canonical number value containing sentinel text
    errors.append(
        refusal(
            lambda: retrieve_comparative(
                fresh.session,
                ComparativeQuery(
                    secret_code,
                    False,
                    AttributeComparison(
                        secret_attr,
                        (AttributeSliceSpec(sentinels[3]), AttributeSliceSpec("3.5")),
                    ),
                ),
            )
        )
    )
    # Damaged hierarchy with sentinel code
    damage_shape(fresh, "two_cycle")
    with pytest.raises(IntegrityError) as caught:
        retrieve_comparative(
            fresh.session,
            ComparativeQuery(secret_code, True, GroupComparison((secret_group, fresh.groups["Municipio A"]))),
        )
    errors.append(caught.value)

    for err in errors:
        payload = f"{err} {err!r} {err.detail!r} {err.entity_ids!r}"
        for sentinel in sentinels:
            assert sentinel not in payload


# --- 4. Single read transaction, shared lock, constant SQL independent of slice count K, batching -----------------


@pytest.mark.parametrize("include", [False, True])
def test_comparative_retrieval_opens_exactly_one_read_and_zero_writes(
    world: World, monkeypatch: pytest.MonkeyPatch, include: bool
) -> None:
    store, _author = session_store(world.session)
    opened: list[str] = []
    real_read = type(store).read

    def counting_read(self: Any) -> Any:
        opened.append("read")
        return real_read(self)

    def refusing_transaction(self: Any) -> Any:
        raise AssertionError("comparative retrieval must never open a write transaction")

    monkeypatch.setattr(type(store), "read", counting_read)
    monkeypatch.setattr(type(store), "transaction", refusing_transaction)

    g_query = ComparativeQuery(
        world.codes["Raiz"],
        include,
        GroupComparison((world.groups["Municipio A"], world.groups["Municipio B"], world.groups["Municipio C"])),
    )
    retrieve_comparative(world.session, g_query)
    assert opened == ["read"]

    opened.clear()
    a_query = ComparativeQuery(
        world.codes["Raiz"],
        include,
        AttributeComparison(
            world.attributes["Sector"],
            (AttributeSliceSpec(EDUCATION), AttributeSliceSpec("Salud"), AttributeSliceSpec(None)),
        ),
    )
    retrieve_comparative(world.session, a_query)
    assert opened == ["read"]


def test_no_write_can_interleave_between_slice_scope_and_quotation_codings(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    outsider = sqlite3.connect(world.path, timeout=0, isolation_level=None)
    attempts: list[str] = []
    real = repo.list_codings_for_quotations

    def interleaving_write(read: Any, quotation_ids: Any, **kwargs: Any) -> Any:
        outsider.execute("BEGIN IMMEDIATE")
        outsider.execute(
            "UPDATE document_group SET description = 'cambiado' WHERE id = ?", (world.groups["Municipio A"],)
        )
        try:
            outsider.execute("COMMIT")
            attempts.append("committed")
        except sqlite3.OperationalError:
            outsider.execute("ROLLBACK")
            attempts.append("blocked")
        return real(read, quotation_ids, **kwargs)

    monkeypatch.setattr(repo, "list_codings_for_quotations", interleaving_write)
    try:
        found = retrieve_comparative(
            world.session,
            ComparativeQuery(
                world.codes["Raiz"],
                True,
                GroupComparison((world.groups["Municipio A"], world.groups["Municipio B"])),
            ),
        )
    finally:
        monkeypatch.undo()
        outsider.close()
    assert attempts == ["blocked"]
    assert found.slices[0].documents_in_slice == 3


def count_statements(call: Callable[[], object], monkeypatch: pytest.MonkeyPatch) -> int:
    """Count repository SQL statements executed via ``repo._reader``."""
    statements = 0
    original = repo._reader

    def counting(q: Any) -> Any:
        nonlocal statements
        statements += 1
        return original(q)

    with monkeypatch.context() as patch:
        patch.setattr(repo, "_reader", counting)
        call()
    return statements


@pytest.mark.parametrize("include", [False, True])
def test_sql_statement_count_is_constant_independent_of_slice_count_k(
    fresh: World, monkeypatch: pytest.MonkeyPatch, include: bool
) -> None:
    """K = 2 vs K = 10 vs K = 20 slices execute the EXACT same number of SQL statements on BOTH axes."""
    # Create 20 groups all sharing coded documents (so the union's kept quotations/codes stay fixed across K)
    groups_20: list[DocumentGroupId] = []
    for i in range(MAX_COMPARISON_SLICES):
        gid = create_document_group(fresh.session, f"Grupo K {i:02d}")
        members = [fresh.documents["Uno"], fresh.documents["Dos"]] if i < 2 else [fresh.documents["Uno"]]
        set_group_members(fresh.session, gid, expected_members=(), members=members)
        groups_20.append(gid)

    # Create a text attribute with 20 distinct slices (val-00 on Uno, Sin valor covering the remaining docs,
    # plus 18 additional canonical slices so the union's kept quotations/codes stay fixed across K = 2, 10, 20).
    tag_attr = create_attribute(fresh.session, "Etiqueta K", AttributeType.TEXT)
    current = document_attributes(fresh.session, fresh.documents["Uno"]).stored
    set_document_attributes(
        fresh.session, fresh.documents["Uno"], expected_values=current, changes={tag_attr: "val-00"}
    )
    attr_slices_20 = (
        AttributeSliceSpec("val-00"),
        AttributeSliceSpec(None),
        *(AttributeSliceSpec(f"val-{i:02d}") for i in range(1, MAX_COMPARISON_SLICES - 1)),
    )

    group_counts: dict[int, int] = {}
    attr_counts: dict[int, int] = {}
    for k in (2, 10, MAX_COMPARISON_SLICES):
        gq = ComparativeQuery(fresh.codes["Raiz"], include, GroupComparison(tuple(groups_20[:k])))
        aq = ComparativeQuery(fresh.codes["Raiz"], include, AttributeComparison(tag_attr, attr_slices_20[:k]))
        group_counts[k] = count_statements(lambda q=gq: retrieve_comparative(fresh.session, q), monkeypatch)  # type: ignore[misc]
        attr_counts[k] = count_statements(lambda q=aq: retrieve_comparative(fresh.session, q), monkeypatch)  # type: ignore[misc]

    assert group_counts[2] == group_counts[10] == group_counts[MAX_COMPARISON_SLICES] > 0, group_counts
    assert attr_counts[2] == attr_counts[10] == attr_counts[MAX_COMPARISON_SLICES] > 0, attr_counts


def test_no_statement_per_document_below_batch_size(fresh: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """Adding documents (without crossing QUERY_CHUNK) does not add SQL statements."""
    query = ComparativeQuery(
        fresh.codes["Raiz"],
        True,
        GroupComparison((fresh.groups["Municipio A"], fresh.groups["Municipio B"])),
    )
    base = count_statements(lambda: retrieve_comparative(fresh.session, query), monkeypatch)
    sources = fresh.path.parent / "fuentes"
    for i in range(15):
        source = sources / f"extra_doc_{i}.txt"
        source.write_bytes(f"extra {i} texto sintetico\n".encode())
        doc_id = import_text_document(fresh.session, source, name=f"ExtraDoc {i}").document_id
        q_id = create_quotation(fresh.session, doc_id, 0, 5).quotation_id
        apply_code(fresh.session, q_id, fresh.codes["Raiz"])
    after = count_statements(lambda: retrieve_comparative(fresh.session, query), monkeypatch)
    assert after == base > 0


@pytest.mark.parametrize("chunk", [1, 2, 3, 5])
def test_query_chunk_boundaries_never_change_comparative_results(
    world: World, monkeypatch: pytest.MonkeyPatch, chunk: int
) -> None:
    queries = [
        ComparativeQuery(
            world.codes["Raiz"],
            True,
            GroupComparison((world.groups["Municipio A"], world.groups["Municipio B"], world.groups["Municipio C"])),
        ),
        ComparativeQuery(
            world.codes["Raiz"],
            False,
            AttributeComparison(
                world.attributes["Sector"],
                (AttributeSliceSpec(EDUCATION), AttributeSliceSpec("Salud"), AttributeSliceSpec(None)),
            ),
        ),
    ]
    baseline = [retrieve_comparative(world.session, q) for q in queries]
    monkeypatch.setattr(repo, "QUERY_CHUNK", chunk)
    for query, expected in zip(queries, baseline, strict=True):
        assert retrieve_comparative(world.session, query) == expected
        run_and_verify(world, query, check_filtered_parity=False)
