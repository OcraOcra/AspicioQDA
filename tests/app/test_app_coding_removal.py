"""Stage 5.7: codings shown with each quotation, and removing exactly one coding (application layer).

Synthetic projects and texts only, under pytest's tmp_path. Removing a coding unlinks one code from one quotation:
the quotation (revision, offsets, snapshot), the code and every other coding stay exactly as stored, and a verified
backup of the state before the change is reused or created first (ADR-004: destructive commands).
"""

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.app import session as session_module
from aspicioqda.app.commands import (
    CodingRemoval,
    apply_code,
    create_code,
    create_quotation,
    import_text_document,
    remove_coding,
)
from aspicioqda.app.queries import CodingView, coded_quotations, codes_for_quotation, quotations_by_document
from aspicioqda.app.session import BackupOutcome, ProjectSession, SessionOpened, session_store
from aspicioqda.domain.errors import AppError, ErrorCode, StorageError
from aspicioqda.domain.ids import CodeId, CodingId, QuotationId
from aspicioqda.interchange.coded_quotations import (
    TEXT_EXPORT_FORMATS,
    ExportFormat,
    ExportSummary,
    NothingToExport,
    export_coded_quotations,
)
from aspicioqda.storage import repo
from aspicioqda.storage.backup import BackupPurpose, backup_folder_for, inspect_backups

type WriteSource = Callable[[str, bytes], Path]

#: Astral emoji, a combining sequence, a ZWJ sequence and a multi-line passage.
TEXT = "Uno \U0001f600 dos\ncafe\u0301 y \U0001f469\u200d\U0001f4bb tres\ncuatro l\u00ednea final\n"


def remove(session: ProjectSession, view: CodingView, quotation_id: QuotationId) -> CodingRemoval:
    return remove_coding(session, view.coding_id, quotation_id=quotation_id, code_id=view.code_id)


def rows(path: Path, sql: str) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute(sql).fetchall())
    finally:
        conn.close()


def build(session: ProjectSession, write_source: WriteSource) -> dict[str, Any]:
    """One document; q1 (astral emoji, multi-line) with three codes, q2 overlapping it with one code, q3 uncoded."""
    doc = import_text_document(session, write_source("entrevista.txt", TEXT.encode())).document_id
    codes = {name: create_code(session, name) for name in ("Tema", "Afecto", "Zeta")}
    q1 = create_quotation(session, doc, TEXT.index("\U0001f600"), TEXT.index("tres")).quotation_id
    q2 = create_quotation(session, doc, TEXT.index("cafe"), TEXT.index("final")).quotation_id  # overlaps q1
    q3 = create_quotation(session, doc, 0, 3).quotation_id
    for name in ("Zeta", "Tema", "Afecto"):
        apply_code(session, q1, codes[name])
    apply_code(session, q2, codes["Tema"])
    return {"doc": doc, "codes": codes, "q1": q1, "q2": q2, "q3": q3}


def views(session: ProjectSession, doc: Any) -> dict[QuotationId, Any]:
    return {v.quotation_id: v for v in quotations_by_document(session, doc)}


# --- associated codes ------------------------------------------------------------------------------------------------


def test_quotations_carry_their_codings_in_export_order(session: ProjectSession, write_source: WriteSource) -> None:
    ids = build(session, write_source)
    shown = views(session, ids["doc"])
    assert [c.code_name for c in shown[ids["q1"]].codings] == ["Afecto", "Tema", "Zeta"]  # name, not apply order
    assert [c.code_name for c in shown[ids["q2"]].codings] == ["Tema"] and shown[ids["q3"]].codings == ()
    for view in shown.values():
        for coding in view.codings:  # each relationship is identified by its own stored id, not by its name
            stored = repo_coding(session, coding.coding_id)
            assert (stored.quotation_id, stored.code_id) == (view.quotation_id, coding.code_id)
    coded = coded_quotations(session, ids["codes"]["Tema"])
    assert [v.quotation_id for v in coded] == [ids["q1"], ids["q2"]]
    assert coded[0].codings == shown[ids["q1"]].codings  # the same codings, whichever query returns them


def repo_coding(session: ProjectSession, coding_id: CodingId) -> Any:
    store, _author = session_store(session)
    with store.read() as read:
        coding = repo.get_coding(read, coding_id)
    assert coding is not None
    return coding


def test_codings_with_equal_names_are_ordered_by_code_id_then_coding_id(
    session: ProjectSession, write_source: WriteSource
) -> None:
    doc = import_text_document(session, write_source("a.txt", b"texto de prueba")).document_id
    parent_a, parent_b = create_code(session, "A"), create_code(session, "B")
    twins = [create_code(session, "Igual", parent_id=parent_a), create_code(session, "Igual", parent_id=parent_b)]
    quotation = create_quotation(session, doc, 0, 5).quotation_id
    for code in reversed(twins):
        apply_code(session, quotation, code)
    (view,) = quotations_by_document(session, doc)
    assert [c.code_id for c in view.codings] == sorted(twins)
    assert [c.code_id for c in codes_for_quotation(session, quotation)] == sorted(twins)  # the same order


# --- removing one coding -------------------------------------------------------------------------------------------


def test_removing_one_of_several_codings_keeps_everything_else(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    ids = build(session, write_source)
    before = views(session, ids["doc"])
    tema = next(c for c in before[ids["q1"]].codings if c.code_name == "Tema")
    others = rows(project_path, "SELECT * FROM coding WHERE id <> '" + tema.coding_id + "' ORDER BY id")
    quotations = rows(project_path, "SELECT * FROM quotation ORDER BY id")
    codes = rows(project_path, "SELECT * FROM code ORDER BY id")

    result = remove(session, tema, ids["q1"])

    assert (result.coding_id, result.quotation_id, result.code_id) == (tema.coding_id, ids["q1"], tema.code_id)
    assert result.remaining_codings == 2 and result.backup in {BackupOutcome.CREATED, BackupOutcome.REUSED}
    assert rows(project_path, "SELECT * FROM coding ORDER BY id") == others  # ids, authors, timestamps unchanged
    assert rows(project_path, "SELECT * FROM quotation ORDER BY id") == quotations  # offsets, snapshot, revision
    assert rows(project_path, "SELECT * FROM code ORDER BY id") == codes  # the code itself is kept
    after = views(session, ids["doc"])
    assert [c.code_name for c in after[ids["q1"]].codings] == ["Afecto", "Zeta"]
    assert after[ids["q2"]].codings == before[ids["q2"]].codings  # Tema stays on the overlapping quotation
    assert [v.quotation_id for v in coded_quotations(session, ids["codes"]["Tema"])] == [ids["q2"]]


def test_removing_the_last_coding_keeps_the_quotation_uncoded(
    session: ProjectSession, write_source: WriteSource
) -> None:
    ids = build(session, write_source)
    (only,) = views(session, ids["doc"])[ids["q2"]].codings
    before = views(session, ids["doc"])[ids["q2"]]
    assert remove(session, only, ids["q2"]).remaining_codings == 0
    after = views(session, ids["doc"])[ids["q2"]]
    assert after.codings == () and (after.start, after.end, after.text_snapshot, after.revision_id) == (
        before.start,
        before.end,
        before.text_snapshot,
        before.revision_id,
    )
    assert after.text_snapshot == TEXT[after.start : after.end]


def test_a_verified_destructive_backup_of_the_pre_change_state_is_taken_or_reused(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    ids = build(session, write_source)
    q1 = views(session, ids["doc"])[ids["q1"]]
    first = remove(session, q1.codings[0], ids["q1"])
    assert first.backup is BackupOutcome.CREATED  # the project changed since the last backup (the codings above)
    backups = inspect_backups(project_path, lock=session._lock, verify_digests=True).backups
    (destructive,) = [b for b in backups if b.record is not None and b.record.purpose is BackupPurpose.DESTRUCTIVE]
    assert destructive.status == "recorded"  # published only after verification; digest re-checked here
    # The backup holds the state *before* the removal: the removed coding is still in it.
    copy = backup_folder_for(project_path) / destructive.file_name
    assert rows(copy, f"SELECT count(*) FROM coding WHERE id = '{q1.codings[0].coding_id}'") == [(1,)]
    # A verified backup of the project exactly as it is now qualifies and is reused instead of a new one.
    assert session.ensure_pre_destructive_backup() is BackupOutcome.CREATED  # the removal changed the project
    second = remove(session, views(session, ids["doc"])[ids["q1"]].codings[0], ids["q1"])
    assert second.backup is BackupOutcome.REUSED


def test_a_failed_backup_refuses_the_removal_and_changes_nothing(
    session: ProjectSession, write_source: WriteSource, project_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = build(session, write_source)
    q1 = views(session, ids["doc"])[ids["q1"]]

    def no_space(*args: object, **kwargs: object) -> None:
        raise StorageError(ErrorCode.INSUFFICIENT_SPACE, detail={"reason": "backup_space"})

    monkeypatch.setattr(session_module, "create_verified_backup", no_space)
    before = rows(project_path, "SELECT * FROM coding ORDER BY id")
    with pytest.raises(StorageError) as caught:
        remove(session, q1.codings[0], ids["q1"])
    assert caught.value.code is ErrorCode.INSUFFICIENT_SPACE and caught.value.detail["reason"] == "pre_change_backup"
    assert rows(project_path, "SELECT * FROM coding ORDER BY id") == before


@pytest.mark.parametrize("wrong", ["quotation", "code", "missing", "twice"])
def test_stale_or_mismatched_requests_are_refused_before_any_backup_or_write(
    session: ProjectSession, write_source: WriteSource, project_path: Path, wrong: str
) -> None:
    ids = build(session, write_source)
    q1 = views(session, ids["doc"])[ids["q1"]]
    coding = q1.codings[0]
    quotation, code, coding_id = ids["q1"], coding.code_id, coding.coding_id
    if wrong == "quotation":
        quotation = ids["q2"]
    elif wrong == "code":
        code = CodeId(ids["codes"]["Zeta"] if coding.code_name != "Zeta" else ids["codes"]["Tema"])
    elif wrong == "missing":
        coding_id = CodingId("00000000-0000-4000-8000-000000000000")
    else:
        remove(session, coding, ids["q1"])
    before = rows(project_path, "SELECT * FROM coding ORDER BY id")
    backups = len(inspect_backups(project_path, lock=session._lock).backups)
    with pytest.raises(AppError) as caught:
        remove_coding(session, coding_id, quotation_id=quotation, code_id=code)
    assert caught.value.code is ErrorCode.REFERENCE_NOT_FOUND and caught.value.detail["entity"] == "coding"
    assert rows(project_path, "SELECT * FROM coding ORDER BY id") == before
    assert len(inspect_backups(project_path, lock=session._lock).backups) == backups  # no needless backup
    assert all(TEXT[:3] not in str(arg) for arg in (caught.value, caught.value.detail))  # content-free


def test_exports_follow_the_committed_codings(
    session: ProjectSession, write_source: WriteSource, tmp_path: Path
) -> None:
    ids = build(session, write_source)
    q2_coding = views(session, ids["doc"])[ids["q2"]].codings[0]
    remove(session, q2_coding, ids["q2"])
    for fmt in TEXT_EXPORT_FORMATS:
        target = tmp_path / f"despues.{fmt.value}"
        outcome = export_coded_quotations(session, target, fmt)
        assert isinstance(outcome, ExportSummary)
        assert (outcome.quotations, outcome.codings, outcome.uncoded_quotations) == (1, 3, 2)
        data = target.read_text(encoding="utf-8")
        assert ids["q2"] not in data and ids["q1"] in data and q2_coding.coding_id not in data
    xlsx_target = tmp_path / "despues.xlsx"
    xlsx_outcome = export_coded_quotations(session, xlsx_target, ExportFormat.XLSX)
    assert isinstance(xlsx_outcome, ExportSummary)
    assert (xlsx_outcome.quotations, xlsx_outcome.codings, xlsx_outcome.uncoded_quotations) == (1, 3, 2)
    for coding in views(session, ids["doc"])[ids["q1"]].codings:
        remove(session, coding, ids["q1"])
    outcome = export_coded_quotations(session, tmp_path / "vacio.csv", ExportFormat.CSV)
    assert isinstance(outcome, NothingToExport) and not (tmp_path / "vacio.csv").exists()
    assert len(quotations_by_document(session, ids["doc"])) == 3  # every quotation is still stored


def test_removals_persist_after_closing_and_reopening(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    ids = build(session, write_source)
    q1 = views(session, ids["doc"])[ids["q1"]]
    remove(session, q1.codings[1], ids["q1"])
    expected = quotations_by_document(session, ids["doc"])
    session.close()
    result = ProjectSession.open(project_path)
    assert isinstance(result, SessionOpened)
    with result.session as again:
        assert quotations_by_document(again, ids["doc"]) == expected
        assert [c.code_name for c in views(again, ids["doc"])[ids["q1"]].codings] == ["Afecto", "Zeta"]
