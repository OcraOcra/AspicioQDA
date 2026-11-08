"""Stage 6b: retrieval of coded quotations by code, optionally including subcodes (application layer, read only).

Synthetic projects and texts only. Expectations come from hand-computed cases and from an independent oracle: a raw
read-only ``sqlite3`` connection with a recursive SQL query for the descendants, so the hierarchy traversal under test
is never compared with itself. The retrieval is a read: nothing is written, repaired or changed (checked by hashing
the project file around damaged-hierarchy refusals).
"""

import hashlib
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.app.commands import apply_code, create_code, create_quotation, import_text_document
from aspicioqda.app.queries import coded_quotations
from aspicioqda.app.retrieval import CodeRetrieval, MatchKind, retrieve_by_code
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.errors import ErrorCode, IntegrityError, ValidationError
from aspicioqda.domain.ids import CodeId, QuotationId, new_id
from aspicioqda.storage import repo
from aspicioqda.storage.integrity import check_full

type WriteSource = Callable[[str, bytes], Path]

ASTRAL = chr(0x1F600)
ZWJ_SEQUENCE = chr(0x1F469) + chr(0x200D) + chr(0x1F4BB)
ACUTE = chr(0x301)
TEXT_ONE = f"Uno {ASTRAL} dos\ncafe{ACUTE} tres {ZWJ_SEQUENCE} fin\nsiete ocho nueve diez once doce\n"
TEXT_TWO = "dos uno tres cuatro cinco seis\n"


@dataclass
class Built:
    codes: dict[str, CodeId]
    q: dict[str, QuotationId]
    doc_one: str
    doc_two: str
    path: Path


def raw_rows(path: Path, sql: str, parameters: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute(sql, parameters).fetchall())
    finally:
        conn.close()


def build(session: ProjectSession, write_source: WriteSource, path: Path) -> Built:
    """Raiz > (Hijo A > Nieto, Hijo B, Igual); Categoria (not codable) > (Igual, Nieta); Solo. Eleven quotations."""
    doc_one = import_text_document(session, write_source("uno.txt", TEXT_ONE.encode()), name="Uno").document_id
    doc_two = import_text_document(session, write_source("dos.txt", TEXT_TWO.encode()), name="Dos").document_id
    c: dict[str, CodeId] = {}
    c["Raiz"] = create_code(session, "Raiz")
    c["A"] = create_code(session, "Hijo A", parent_id=c["Raiz"])
    c["N"] = create_code(session, "Nieto", parent_id=c["A"])
    c["B"] = create_code(session, "Hijo B", parent_id=c["Raiz"])
    c["I1"] = create_code(session, "Igual", parent_id=c["Raiz"])
    c["K"] = create_code(session, "Categoria", is_codable=False)
    c["I2"] = create_code(session, "Igual", parent_id=c["K"])
    c["KN"] = create_code(session, "Nieta", parent_id=c["K"])
    c["S"] = create_code(session, "Solo")
    cafe = TEXT_ONE.index("cafe")
    spans = {
        "a": (doc_one, 0, 3),  # "Uno"
        "b": (doc_one, TEXT_ONE.index(ASTRAL), TEXT_ONE.index(ASTRAL) + 1),  # one astral character
        "c": (doc_one, TEXT_ONE.index("dos"), TEXT_ONE.index("dos") + 3),
        "d": (doc_one, cafe, cafe + 5),  # "cafe" + combining acute
        "e": (doc_one, cafe, cafe + 4),  # ends between "e" and its acute: a split cluster, stored exactly
        "f": (
            doc_one,
            TEXT_ONE.index(ZWJ_SEQUENCE),
            TEXT_ONE.index(ZWJ_SEQUENCE) + 1,
        ),  # first code point of a ZWJ sequence
        "g": (doc_one, TEXT_ONE.index("siete"), TEXT_ONE.index("siete") + 10),
        "h": (doc_one, TEXT_ONE.index("nueve"), TEXT_ONE.index("nueve") + 5),
        "i": (doc_one, TEXT_ONE.index("diez"), TEXT_ONE.index("diez") + 4),  # never coded
        "j": (doc_two, 0, 7),
        "k": (doc_two, 0, 7),  # the same range as j: ordered by id
        "l": (doc_two, TEXT_TWO.index("tres"), TEXT_TWO.index("tres") + 4),
    }
    q: dict[str, QuotationId] = {}
    for name, (document, start, end) in spans.items():
        q[name] = create_quotation(session, document, start, end).quotation_id
    codings = {
        "a": ("Raiz", "N"),  # the parent and a grandchild
        "b": ("A", "B"),  # two descendants of Raiz, none of Raiz itself
        "c": ("N",),
        "d": ("Raiz", "S"),  # one matching and one unrelated coding
        "e": ("I1", "S"),
        "f": ("I2",),
        "g": ("KN",),
        "h": ("A",),
        "j": ("B",),
        "k": ("Raiz",),
        "l": ("A", "N"),
    }
    for name, names in codings.items():
        for code in names:
            apply_code(session, q[name], c[code])
    return Built(c, q, doc_one, doc_two, path)


@pytest.fixture
def built(session: ProjectSession, write_source: WriteSource, project_path: Path) -> Built:
    return build(session, write_source, project_path)


# --- the independent oracle ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Oracle:
    quotations: list[str]  # ids in the documented order
    matched: dict[str, set[str]]  # quotation id -> ids of its matching codings
    direct: set[str]
    descendants: int


def oracle(path: Path, code_id: str, include: bool) -> Oracle:
    """What the stored rows say, by a recursive SQL query (a different algorithm from the retrieval's traversal)."""
    if include:
        codes = [
            r[0]
            for r in raw_rows(
                path,
                "WITH RECURSIVE sub(id) AS (SELECT ?1 UNION SELECT k.id FROM code k JOIN sub s ON k.parent_id = s.id)"
                " SELECT id FROM sub",
                (code_id,),
            )
        ]
    else:
        codes = [code_id]
    marks = ",".join("?" * len(codes))
    rows = raw_rows(path, f"SELECT id, quotation_id, code_id FROM coding WHERE code_id IN ({marks})", tuple(codes))
    matched: dict[str, set[str]] = {}
    direct: set[str] = set()
    for coding_id, quotation_id, applied in rows:
        matched.setdefault(quotation_id, set()).add(coding_id)
        if applied == code_id:
            direct.add(quotation_id)
    ordered = [
        r[0]
        for r in raw_rows(
            path,
            "SELECT q.id FROM quotation q ORDER BY (SELECT created_at FROM document d WHERE d.id = q.document_id),"
            " q.document_id, q.start_cp, q.end_cp, q.id",
        )
        if r[0] in matched
    ]
    return Oracle(ordered, matched, direct, len(codes) - 1)


def check_against_oracle(result: CodeRetrieval, expected: Oracle) -> None:
    assert [r.view.quotation_id for r in result.quotations] == expected.quotations
    for item in result.quotations:
        assert {m.coding_id for m in item.matched} == expected.matched[item.view.quotation_id]
        assert len(item.matched) == len(expected.matched[item.view.quotation_id])  # no coding listed twice
    assert result.total_quotations == len(expected.quotations) == len(result.quotations)
    assert result.direct_quotations == len(expected.direct)
    assert result.subcode_only_quotations == len(expected.quotations) - len(expected.direct)
    assert result.matching_codings == sum(len(v) for v in expected.matched.values())
    assert result.descendant_codes == expected.descendants


# --- compatibility and the oracle for every code ------------------------------------------------------------------


def test_with_subcodes_off_the_result_equals_the_existing_direct_query_for_every_code(
    session: ProjectSession, built: Built
) -> None:
    for code_id in built.codes.values():
        result = retrieve_by_code(session, code_id, False)
        existing = coded_quotations(session, code_id)
        assert tuple(r.view for r in result.quotations) == existing  # same views, same order, all codings
        assert result.subcode_only_quotations == 0 and result.descendant_codes == 0
        assert all(m.match is MatchKind.DIRECT and m.depth == 0 for r in result.quotations for m in r.matched)
        check_against_oracle(result, oracle(built.path, code_id, False))


@pytest.mark.parametrize("include", [False, True])
def test_every_code_matches_the_sql_oracle(session: ProjectSession, built: Built, include: bool) -> None:
    for code_id in built.codes.values():
        check_against_oracle(retrieve_by_code(session, code_id, include), oracle(built.path, code_id, include))


# --- hand-computed cases -------------------------------------------------------------------------------------------


def names_of(built: Built, result: CodeRetrieval) -> list[str]:
    by_id = {v: k for k, v in built.q.items()}
    return [by_id[r.view.quotation_id] for r in result.quotations]


def test_raiz_with_subcodes_hand_computed(session: ProjectSession, built: Built) -> None:
    result = retrieve_by_code(session, built.codes["Raiz"], True)
    in_doc_one = [n for n in names_of(built, result) if n in set("abcdeghi")]
    # by start, then end: a, b, c, then e (shorter) before d (same start), then h; f and g are not coded below Raiz
    assert in_doc_one == ["a", "b", "c", "e", "d", "h"]
    assert {n for n in names_of(built, result) if n in set("jkl")} == {"j", "k", "l"}
    assert names_of(built, result)[-3:][2] == "l"
    assert (result.total_quotations, result.direct_quotations, result.subcode_only_quotations) == (9, 3, 6)
    assert result.matching_codings == 12 and result.descendant_codes == 4
    assert result.code_name == "Raiz" and result.is_codable


def test_raiz_without_subcodes_hand_computed(session: ProjectSession, built: Built) -> None:
    result = retrieve_by_code(session, built.codes["Raiz"], False)
    assert set(names_of(built, result)) == {"a", "d", "k"}
    assert (result.total_quotations, result.direct_quotations, result.subcode_only_quotations) == (3, 3, 0)
    assert result.matching_codings == 3 and result.descendant_codes == 0


def test_hijo_a_hand_computed(session: ProjectSession, built: Built) -> None:
    result = retrieve_by_code(session, built.codes["A"], True)
    assert set(names_of(built, result)) == {"a", "b", "c", "h", "l"}
    assert (result.total_quotations, result.direct_quotations, result.subcode_only_quotations) == (5, 3, 2)
    assert result.matching_codings == 6 and result.descendant_codes == 1


def test_a_quotation_with_the_parent_and_a_descendant_appears_once_with_both_matches(
    session: ProjectSession, built: Built
) -> None:
    result = retrieve_by_code(session, built.codes["Raiz"], True)
    (item,) = [r for r in result.quotations if r.view.quotation_id == built.q["a"]]
    assert [(m.match, m.code_id, m.depth, m.path) for m in item.matched] == [
        (MatchKind.DIRECT, built.codes["Raiz"], 0, ("Raiz",)),
        (MatchKind.SUBCODE, built.codes["N"], 2, ("Raiz", "Hijo A", "Nieto")),
    ]
    assert item.has_direct
    assert sum(1 for r in result.quotations if r.view.quotation_id == built.q["a"]) == 1


def test_a_quotation_matched_by_two_descendants_keeps_both_codings_and_is_subcode_only(
    session: ProjectSession, built: Built
) -> None:
    result = retrieve_by_code(session, built.codes["Raiz"], True)
    (item,) = [r for r in result.quotations if r.view.quotation_id == built.q["b"]]
    assert [(m.code_id, m.match) for m in item.matched] == [
        (built.codes["A"], MatchKind.SUBCODE),
        (built.codes["B"], MatchKind.SUBCODE),
    ]  # depth 1 both, then by name: "Hijo A" before "Hijo B"
    assert not item.has_direct


def test_non_matching_codings_stay_in_the_quotation_view(session: ProjectSession, built: Built) -> None:
    result = retrieve_by_code(session, built.codes["Raiz"], True)
    (item,) = [r for r in result.quotations if r.view.quotation_id == built.q["d"]]
    assert {c.code_id for c in item.view.codings} == {built.codes["Raiz"], built.codes["S"]}  # Solo did not match
    assert [m.code_id for m in item.matched] == [built.codes["Raiz"]]
    assert item.view == next(
        v for v in coded_quotations(session, built.codes["Raiz"]) if v.quotation_id == built.q["d"]
    )


def test_a_non_codable_category_can_be_selected_and_its_descendants_are_found(
    session: ProjectSession, built: Built
) -> None:
    direct = retrieve_by_code(session, built.codes["K"], False)
    assert direct.quotations == () and direct.total_quotations == 0 and not direct.is_codable
    result = retrieve_by_code(session, built.codes["K"], True)
    assert set(names_of(built, result)) == {"f", "g"}
    assert (result.direct_quotations, result.subcode_only_quotations, result.total_quotations) == (0, 2, 2)
    assert result.matching_codings == 2 and result.descendant_codes == 2 and not result.is_codable


def test_equal_names_under_different_parents_stay_distinct(session: ProjectSession, built: Built) -> None:
    raiz = retrieve_by_code(session, built.codes["Raiz"], True)
    category = retrieve_by_code(session, built.codes["K"], True)
    (e,) = [r for r in raiz.quotations if r.view.quotation_id == built.q["e"]]
    (f,) = [r for r in category.quotations if r.view.quotation_id == built.q["f"]]
    assert (e.matched[0].code_name, f.matched[0].code_name) == ("Igual", "Igual")  # the same name ...
    assert e.matched[0].code_id == built.codes["I1"] and f.matched[0].code_id == built.codes["I2"]  # ... two codes
    assert e.matched[0].path == ("Raiz", "Igual") and f.matched[0].path == ("Categoria", "Igual")
    only_first = retrieve_by_code(session, built.codes["I1"], True)
    assert names_of(built, only_first) == ["e"]  # selecting by id never mixes them up
    assert retrieve_by_code(session, built.codes["I2"], True).quotations[0].view.quotation_id == built.q["f"]


# --- order, Unicode, errors ----------------------------------------------------------------------------------------


def test_the_order_is_deterministic_and_ties_are_broken_by_id(session: ProjectSession, built: Built) -> None:
    first = retrieve_by_code(session, built.codes["Raiz"], True)
    again = retrieve_by_code(session, built.codes["Raiz"], True)
    assert first == again
    in_two = [r.view.quotation_id for r in first.quotations if r.view.document_id == built.doc_two]
    assert in_two[:2] == sorted([built.q["j"], built.q["k"]])  # identical ranges: by quotation id
    expected = oracle(built.path, built.codes["Raiz"], True).quotations
    assert [r.view.quotation_id for r in first.quotations] == expected


def test_stored_ids_revisions_ranges_and_snapshots_are_returned_exactly(session: ProjectSession, built: Built) -> None:
    result = retrieve_by_code(session, built.codes["Raiz"], True)
    stored = {
        r[0]: r
        for r in raw_rows(
            built.path,
            "SELECT id, document_id, revision_id, revision_text_sha256, start_cp, end_cp, text_snapshot FROM quotation",
        )
    }
    texts = {built.doc_one: TEXT_ONE, built.doc_two: TEXT_TWO}
    for item in result.quotations:
        view = item.view
        row = stored[view.quotation_id]
        assert (view.document_id, view.revision_id, view.revision_text_sha256) == (row[1], row[2], row[3])
        assert (view.start, view.end, view.text_snapshot) == (row[4], row[5], row[6])
        assert view.text_snapshot == texts[view.document_id][view.start : view.end]  # code points, never searched for
    snapshots = {r.view.quotation_id: r.view.text_snapshot for r in result.quotations}
    assert snapshots[built.q["b"]] == ASTRAL
    assert snapshots[built.q["d"]] == "cafe" + ACUTE
    assert snapshots[built.q["e"]] == "cafe"  # split cluster: stored exactly, not snapped
    sequence_quotation = retrieve_by_code(session, built.codes["I2"], False).quotations[0].view
    assert sequence_quotation.text_snapshot == ZWJ_SEQUENCE[0]  # the first code point of a ZWJ sequence


def test_an_unknown_code_is_refused(session: ProjectSession, built: Built) -> None:
    for include in (False, True):
        with pytest.raises(ValidationError) as caught:
            retrieve_by_code(session, CodeId(new_id()), include)
        assert caught.value.code is ErrorCode.REFERENCE_NOT_FOUND


def test_a_leaf_code_and_a_code_without_codings(session: ProjectSession, built: Built) -> None:
    empty = create_code(session, "Vacio", parent_id=built.codes["S"])
    for include in (False, True):
        result = retrieve_by_code(session, empty, include)
        assert result.quotations == () and (result.total_quotations, result.matching_codings) == (0, 0)
    solo = retrieve_by_code(session, built.codes["S"], True)
    assert set(names_of(built, solo)) == {"d", "e"} and solo.descendant_codes == 1


# --- damaged hierarchies: fail closed, nothing repaired ------------------------------------------------------------


def damage(path: Path, statements: list[tuple[str, tuple[Any, ...]]]) -> None:
    raw = sqlite3.connect(path, isolation_level=None)
    try:
        raw.execute("PRAGMA foreign_keys = OFF")
        for sql, parameters in statements:
            raw.execute(sql, parameters)
    finally:
        raw.close()


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize("shape", ["two_cycle", "three_cycle", "below_a_category", "missing_parent", "orphan_subtree"])
def test_a_damaged_hierarchy_is_refused_with_subcodes_and_nothing_is_changed(
    session: ProjectSession, built: Built, shape: str
) -> None:
    c = built.codes
    update = "UPDATE code SET parent_id = ? WHERE id = ?"
    by_shape: dict[str, list[tuple[str, tuple[Any, ...]]]] = {
        "two_cycle": [(update, (c["N"], c["A"]))],  # Hijo A and Nieto are each other's ancestor
        "three_cycle": [(update, (c["N"], c["Raiz"]))],  # Raiz > Hijo A > Nieto > Raiz
        "below_a_category": [(update, (c["I2"], c["K"]))],  # Categoria and Igual (its child) in a cycle; Nieta below
        "missing_parent": [(update, (new_id(), c["B"]))],
        "orphan_subtree": [(update, (new_id(), c["A"]))],  # Hijo A has no parent row; Nieto hangs below it
    }
    damage(built.path, by_shape[shape])
    before_rows = raw_rows(built.path, "SELECT * FROM code ORDER BY id")
    before_digest = file_digest(built.path)
    for selected in ("S", "Raiz", "B"):  # the check is global: even a code far from the damage is refused
        with pytest.raises(IntegrityError) as caught:
            retrieve_by_code(session, c[selected], True)
        assert caught.value.code is ErrorCode.INVALID_STORED_RECORD
        assert caught.value.detail["reason"] == "code_hierarchy"
        assert 1 <= len(caught.value.entity_ids) <= 20
    assert raw_rows(built.path, "SELECT * FROM code ORDER BY id") == before_rows  # nothing repaired
    assert file_digest(built.path) == before_digest  # the project file is byte for byte unchanged
    for code_id in c.values():  # without subcodes the direct query is unaffected and still matches the oracle
        result = retrieve_by_code(session, code_id, False)
        assert tuple(r.view for r in result.quotations) == coded_quotations(session, code_id)
        check_against_oracle(result, oracle(built.path, code_id, False))


def test_the_ids_reported_for_a_cycle_are_the_unreachable_codes(session: ProjectSession, built: Built) -> None:
    c = built.codes
    damage(built.path, [("UPDATE code SET parent_id = ? WHERE id = ?", (c["N"], c["A"]))])
    with pytest.raises(IntegrityError) as caught:
        retrieve_by_code(session, c["Raiz"], True)
    assert set(caught.value.entity_ids) == {c["A"], c["N"]}


def test_more_than_twenty_damaged_codes_are_reported_by_at_most_twenty_ids(
    session: ProjectSession, built: Built
) -> None:
    parent = built.codes["S"]
    ids = [create_code(session, f"Hoja {i:02d}", parent_id=parent) for i in range(25)]
    damage(built.path, [("UPDATE code SET parent_id = ? WHERE id = ?", (ids[1], parent))])
    with pytest.raises(IntegrityError) as caught:
        retrieve_by_code(session, built.codes["Raiz"], True)
    assert len(caught.value.entity_ids) == 20 and set(caught.value.entity_ids) <= {parent, *ids}


def test_the_check_is_not_recursive_a_very_deep_hierarchy_works(session: ProjectSession, built: Built) -> None:
    parent = built.codes["S"]
    for level in range(1500):  # deeper than Python's default recursion limit
        parent = create_code(session, f"Nivel {level}", parent_id=parent)
    result = retrieve_by_code(session, built.codes["S"], True)
    assert result.descendant_codes == 1500
    assert set(names_of(built, result)) == {"d", "e"}


# --- read-only, consistency, reopening, batching -------------------------------------------------------------------


def test_retrieval_does_not_change_the_project(session: ProjectSession, built: Built) -> None:
    before = file_digest(built.path)
    for code_id in built.codes.values():
        retrieve_by_code(session, code_id, False)
        retrieve_by_code(session, code_id, True)
    assert file_digest(built.path) == before
    from aspicioqda.app.session import session_store

    store, _author = session_store(session)
    report = check_full(store)
    assert report.is_clean and report.complete, report.violations


def test_the_retrieval_is_read_in_one_transaction_no_write_can_interleave(
    session: ProjectSession, built: Built, monkeypatch: pytest.MonkeyPatch
) -> None:
    outsider = sqlite3.connect(built.path, timeout=0, isolation_level=None)
    attempts: list[str] = []
    real = repo.list_codings_for_codes

    def interleaving_write(read: Any, code_ids: Any, **kwargs: Any) -> Any:
        outsider.execute("BEGIN IMMEDIATE")
        outsider.execute("UPDATE code SET name = 'Cambiado' WHERE id = ?", (built.codes["Raiz"],))
        try:
            outsider.execute("COMMIT")
            attempts.append("committed")
        except sqlite3.OperationalError:
            outsider.execute("ROLLBACK")
            attempts.append("blocked")
        return real(read, code_ids, **kwargs)

    monkeypatch.setattr(repo, "list_codings_for_codes", interleaving_write)
    try:
        result = retrieve_by_code(session, built.codes["Raiz"], True)
    finally:
        monkeypatch.undo()
        outsider.close()
    assert attempts == ["blocked"]  # the shared lock of the read transaction is held to the end
    assert result.code_name == "Raiz"


def test_results_are_the_same_after_closing_and_reopening(
    session: ProjectSession, built: Built, project_path: Path
) -> None:
    before = {
        (code, include): retrieve_by_code(session, cid, include)
        for code, cid in built.codes.items()
        for include in (False, True)
    }
    session.close()
    reopened = ProjectSession.open(project_path)
    assert isinstance(reopened, SessionOpened)
    with reopened.session as again:
        for (code, include), expected in before.items():
            assert retrieve_by_code(again, built.codes[code], include) == expected


@pytest.mark.parametrize("chunk", [1, 2, 3, 5])
def test_batch_reads_give_the_same_result_whatever_the_chunk_size(
    session: ProjectSession, built: Built, monkeypatch: pytest.MonkeyPatch, chunk: int
) -> None:
    expected = {
        (code, include): retrieve_by_code(session, cid, include)
        for code, cid in built.codes.items()
        for include in (False, True)
    }
    monkeypatch.setattr(repo, "QUERY_CHUNK", chunk)
    for (code, include), wanted in expected.items():
        assert retrieve_by_code(session, built.codes[code], include) == wanted  # across chunk boundaries too


def test_the_batch_repository_readers_match_the_simple_ones(session: ProjectSession, built: Built) -> None:
    from aspicioqda.app.session import session_store

    store, _author = session_store(session)
    with store.read() as read:
        all_ids = [QuotationId(r[0]) for r in raw_rows(built.path, "SELECT id FROM quotation ORDER BY id")]
        by_code = {cid: repo.list_quotations_for_code(read, cid) for cid in built.codes.values()}
        for code_id, simple in by_code.items():
            ids = [q.id for q in simple]
            for chunk in (1, 2, 4, None):
                assert repo.list_quotations_by_ids(read, ids, chunk=chunk) == simple
                assert repo.list_quotations_by_ids(read, [*ids, *ids], chunk=chunk) == simple  # repeated ids read once
            codings = repo.list_codings_for_codes(read, [code_id], chunk=1)
            assert {c.quotation_id for c in codings} == set(ids)
        everything = repo.list_codings_for_quotations(read, all_ids, chunk=3)
        assert everything == sorted(
            [c for q in all_ids for c in repo.list_codings(read, q)], key=lambda c: (c.created_at, c.id)
        )
        assert repo.list_quotations_by_ids(read, [QuotationId(new_id())]) == []  # an unknown id is absent
        assert repo.list_codings_for_codes(read, []) == [] and repo.list_quotations_by_ids(read, []) == []
        with pytest.raises(Exception, match="chunk_size"):
            repo.list_quotations_by_ids(read, all_ids, chunk=0)
