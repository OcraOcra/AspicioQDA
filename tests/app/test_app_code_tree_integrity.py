"""Stage 6b.1: the code tree, retrieval and codebook export share one fail-closed hierarchy check (app layer).

Synthetic projects only. A damaged hierarchy (a missing parent, a cycle, codes unreachable from the roots) never gives a
partial tree: ``code_hierarchy`` refuses with ``IntegrityError(INVALID_STORED_RECORD, reason=code_hierarchy)``, exactly
as retrieval with subcodes and the codebook export do (same ids, from the one validator), and nothing is repaired or
written. A valid hierarchy gives the same order and depths as before.
"""

import hashlib
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.app.commands import create_code
from aspicioqda.app.exports import codebook_export
from aspicioqda.app.queries import code_hierarchy
from aspicioqda.app.retrieval import retrieve_by_code
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.errors import ErrorCode, IntegrityError
from aspicioqda.domain.ids import CodeId, new_id

type WriteSource = Callable[[str, bytes], Path]

ASTRAL = chr(0x1F600)
ACUTE = chr(0x301)


def raw_rows(path: Path, sql: str) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute(sql).fetchall())
    finally:
        conn.close()


def build(session: ProjectSession) -> dict[str, CodeId]:
    """Three roots (one a category), four levels, equal names under different parents, Unicode names that sort by code
    point (a precomposed letter, a decomposed one, an astral character) and a code created before its siblings."""
    c: dict[str, CodeId] = {}
    c["Zeta"] = create_code(session, "Zeta")
    c["Alfa"] = create_code(session, "Alfa")
    c["Cat"] = create_code(session, "Categoria", is_codable=False)
    c["Hijo"] = create_code(session, "Hijo", parent_id=c["Alfa"])
    c["Nieto"] = create_code(session, "Nieto", parent_id=c["Hijo"])
    c["Bis"] = create_code(session, "Bisnieto", parent_id=c["Nieto"])
    c["Igual1"] = create_code(session, "Igual", parent_id=c["Alfa"])
    c["Igual2"] = create_code(session, "Igual", parent_id=c["Cat"])
    c["Pre"] = create_code(session, chr(0xE9) + "tica", parent_id=c["Cat"])  # a precomposed e with an acute accent
    c["Dec"] = create_code(session, "e" + ACUTE + "tica", parent_id=c["Cat"])  # the decomposed spelling: another name
    c["Astral"] = create_code(session, ASTRAL + " emoci" + chr(0xF3) + "n", parent_id=c["Zeta"])
    return c


def reference_order(path: Path) -> list[tuple[str, int]]:
    """The pre-Stage-6b.1 algorithm (recursive walk down from the roots, siblings by name then id) on the raw rows."""
    rows = raw_rows(path, "SELECT id, parent_id, name FROM code")
    children: dict[str | None, list[tuple[str, str]]] = {}
    for code_id, parent_id, name in rows:
        children.setdefault(parent_id, []).append((name, code_id))
    out: list[tuple[str, int]] = []

    def visit(parent: str | None, depth: int) -> None:
        for _name, code_id in sorted(children.get(parent, [])):
            out.append((code_id, depth))
            visit(code_id, depth + 1)

    visit(None, 0)
    return out


def damage(path: Path, statements: list[tuple[str, tuple[Any, ...]]]) -> None:
    raw = sqlite3.connect(path, isolation_level=None)
    try:
        raw.execute("PRAGMA foreign_keys = OFF")
        for sql, parameters in statements:
            raw.execute(sql, parameters)
    finally:
        raw.close()


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


UPDATE = "UPDATE code SET parent_id = ? WHERE id = ?"


def damage_by_shape(c: dict[str, CodeId]) -> dict[str, list[tuple[str, tuple[Any, ...]]]]:
    return {
        "two_cycle": [(UPDATE, (c["Nieto"], c["Hijo"]))],  # Hijo and Nieto are each other's ancestor
        "three_cycle": [(UPDATE, (c["Bis"], c["Alfa"]))],  # Alfa > Hijo > Nieto > Bisnieto > Alfa
        "below_a_category": [(UPDATE, (c["Pre"], c["Cat"]))],  # Categoria below its own child
        "missing_parent": [(UPDATE, (new_id(), c["Igual1"]))],
        "orphan_subtree": [(UPDATE, (new_id(), c["Hijo"]))],  # Hijo has no parent row; Nieto and Bisnieto hang below it
    }


# --- valid hierarchies render as before ----------------------------------------------------------------------------


def test_a_valid_hierarchy_has_the_same_order_and_depths_as_before(session: ProjectSession, project_path: Path) -> None:
    build(session)
    nodes = code_hierarchy(session)
    assert [(n.code_id, n.depth) for n in nodes] == reference_order(project_path)
    assert len(nodes) == 11 and [n.depth for n in nodes][:1] == [0]
    by_id = {n.code_id: n for n in nodes}
    assert all(n.parent_id is None or by_id[n.parent_id].depth == n.depth - 1 for n in nodes)
    assert [n.name for n in nodes if n.depth == 0] == sorted(n.name for n in nodes if n.depth == 0)  # code points


def test_an_empty_codebook_and_a_single_code(session: ProjectSession) -> None:
    assert code_hierarchy(session) == ()
    only = create_code(session, "Unico")
    assert [(n.code_id, n.depth) for n in code_hierarchy(session)] == [(only, 0)]


def test_a_very_deep_hierarchy_is_not_limited_by_the_recursion_limit(session: ProjectSession) -> None:
    parent = create_code(session, "Nivel 0")
    for level in range(1, 1500):  # deeper than Python's default recursion limit of 1000
        parent = create_code(session, f"Nivel {level}", parent_id=parent)
    nodes = code_hierarchy(session)
    assert [n.depth for n in nodes] == list(range(1500))
    export = codebook_export(session)
    assert len(export.codes) == 1500 and export.codes[-1].number.count(".") == 1499


# --- damaged hierarchies are refused by all three readers, with the same ids ------------------------------------------


@pytest.mark.parametrize("shape", ["two_cycle", "three_cycle", "below_a_category", "missing_parent", "orphan_subtree"])
def test_a_damaged_hierarchy_is_refused_everywhere_and_nothing_is_changed(
    session: ProjectSession, project_path: Path, shape: str
) -> None:
    c = build(session)
    damage(project_path, damage_by_shape(c)[shape])
    before_rows = raw_rows(project_path, "SELECT * FROM code ORDER BY id")
    before_digest = digest(project_path)
    reported: list[set[str]] = []
    for read in (
        lambda: code_hierarchy(session),
        lambda: codebook_export(session),
        lambda: retrieve_by_code(session, c["Zeta"], True),  # a code far from the damage: the check is global
    ):
        with pytest.raises(IntegrityError) as caught:
            read()
        assert caught.value.code is ErrorCode.INVALID_STORED_RECORD
        assert caught.value.detail["reason"] == "code_hierarchy" and caught.value.detail["entity"] == "code"
        assert 1 <= len(caught.value.entity_ids) <= 20
        reported.append(set(caught.value.entity_ids))
    assert reported[0] == reported[1] == reported[2]  # one validator: the same offending codes
    assert raw_rows(project_path, "SELECT * FROM code ORDER BY id") == before_rows  # nothing repaired
    assert digest(project_path) == before_digest  # the file is byte for byte unchanged


def test_the_reported_ids_for_a_cycle_are_the_unreachable_codes(session: ProjectSession, project_path: Path) -> None:
    c = build(session)
    damage(project_path, damage_by_shape(c)["two_cycle"])
    with pytest.raises(IntegrityError) as caught:
        code_hierarchy(session)
    # Hijo and Nieto are in the cycle; Bisnieto hangs below it: none can be reached from a root
    assert set(caught.value.entity_ids) == {c["Hijo"], c["Nieto"], c["Bis"]}


def test_no_state_is_kept_between_calls_repairing_the_file_outside_gives_the_full_tree_again(
    session: ProjectSession, project_path: Path
) -> None:
    c = build(session)
    expected = code_hierarchy(session)
    damage(project_path, damage_by_shape(c)["two_cycle"])
    with pytest.raises(IntegrityError):
        code_hierarchy(session)
    damage(project_path, [(UPDATE, (c["Alfa"], c["Hijo"]))])  # put the original parent back (outside the application)
    assert code_hierarchy(session) == expected  # nothing partial was cached anywhere


def test_more_than_twenty_damaged_codes_are_reported_by_at_most_twenty_ids(
    session: ProjectSession, project_path: Path
) -> None:
    c = build(session)
    ids = [create_code(session, f"Hoja {i:02d}", parent_id=c["Zeta"]) for i in range(25)]
    damage(project_path, [(UPDATE, (ids[0], c["Zeta"]))])  # Zeta below its own child: 26 codes unreachable
    with pytest.raises(IntegrityError) as caught:
        code_hierarchy(session)
    assert len(caught.value.entity_ids) == 20 and set(caught.value.entity_ids) <= {c["Zeta"], *ids, c["Astral"]}


# --- can a damaged hierarchy reach an open project? -------------------------------------------------------------------


def test_a_project_with_a_cycle_opens_and_the_tree_then_refuses(project_path: Path) -> None:
    """The open-time check is the fast one: it finds a missing parent (a foreign-key violation) but looks for cycles
    only in the full check. So a cycle written outside the application is opened, and every reader must validate."""
    created = ProjectSession.create(project_path, project_name="P", author_name="A")
    assert isinstance(created, SessionOpened)
    a = create_code(created.session, "A")
    b = create_code(created.session, "B", parent_id=a)
    created.session.close()
    damage(project_path, [(UPDATE, (b, a))])
    reopened = ProjectSession.open(project_path)
    assert isinstance(reopened, SessionOpened)  # a cycle does not stop the project from opening
    with reopened.session as session, pytest.raises(IntegrityError) as caught:
        code_hierarchy(session)
    assert set(caught.value.entity_ids) == {a, b}


def test_a_project_with_a_missing_parent_is_refused_at_open(project_path: Path) -> None:
    created = ProjectSession.create(project_path, project_name="P", author_name="A")
    assert isinstance(created, SessionOpened)
    a = create_code(created.session, "A")
    b = create_code(created.session, "B", parent_id=a)
    created.session.close()
    damage(project_path, [(UPDATE, (new_id(), b))])
    assert not isinstance(ProjectSession.open(project_path), SessionOpened)  # the foreign-key check finds it
