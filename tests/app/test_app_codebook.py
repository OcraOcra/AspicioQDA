"""Stage 5.8: editing codes (name, description, colour) and moving them in the hierarchy (application layer).

Synthetic projects and texts only. A code edit is global (every coding shows the new values) and writes one code row:
ids, codability, creation metadata, codings, quotations and snapshots stay exactly as stored. Like other
destructive commands, it is preceded by a verified backup of the state before the change.
"""

import sqlite3
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.app import session as session_module
from aspicioqda.app.commands import (
    CodeChange,
    apply_code,
    create_code,
    create_quotation,
    edit_code,
    import_text_document,
    move_code,
    remove_coding,
)
from aspicioqda.app.queries import CodeNode, code_hierarchy, coded_quotations, quotations_by_document
from aspicioqda.app.session import BackupOutcome, ProjectSession, SessionOpened
from aspicioqda.domain.errors import AppError, ErrorCode, StorageError
from aspicioqda.domain.ids import CodeId
from aspicioqda.interchange.coded_quotations import ExportFormat, export_coded_quotations
from aspicioqda.storage.backup import BackupPurpose, inspect_backups

type WriteSource = Callable[[str, bytes], Path]

TEXT = "Uno \U0001f600 dos\ncafe\u0301 tres =1+1\ncuatro fin\n"


def rows(path: Path, sql: str) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute(sql).fetchall())
    finally:
        conn.close()


def node(session: ProjectSession, code_id: CodeId) -> CodeNode:
    return next(n for n in code_hierarchy(session) if n.code_id == code_id)


def tree(session: ProjectSession) -> list[tuple[int, str]]:
    return [(n.depth, n.name) for n in code_hierarchy(session)]


def build(session: ProjectSession, write_source: WriteSource) -> dict[str, Any]:
    """Codes Tema (two codings), Afecto (one coding) and Categoria > Sub; three quotations."""
    doc = import_text_document(session, write_source("e.txt", TEXT.encode())).document_id
    codes = {name: create_code(session, name) for name in ("Tema", "Afecto", "Categoria")}
    codes["Sub"] = create_code(session, "Sub", parent_id=codes["Categoria"])
    q1 = create_quotation(session, doc, TEXT.index("\U0001f600"), TEXT.index("tres")).quotation_id
    q2 = create_quotation(session, doc, TEXT.index("cafe"), TEXT.index("fin")).quotation_id
    q3 = create_quotation(session, doc, 0, 3).quotation_id
    apply_code(session, q1, codes["Tema"])
    apply_code(session, q2, codes["Tema"])
    apply_code(session, q2, codes["Afecto"])
    apply_code(session, q3, codes["Sub"])
    return {"doc": doc, "codes": codes, "q1": q1, "q2": q2, "q3": q3}


def snapshot(path: Path) -> dict[str, list[tuple[Any, ...]]]:
    return {
        table: rows(path, f"SELECT * FROM {table} ORDER BY id")
        for table in ("coding", "quotation", "source_revision", "document", "author", "project_info")
    }


def refused(action: Callable[[], object], code: ErrorCode) -> AppError:
    with pytest.raises(AppError) as caught:
        action()
    assert caught.value.code is code, str(caught.value)
    return caught.value


# --- editing ---------------------------------------------------------------------------------------------------------


def test_renaming_a_code_is_global_and_keeps_every_id_and_snapshot(
    session: ProjectSession, write_source: WriteSource, project_path: Path, tmp_path: Path
) -> None:
    ids = build(session, write_source)
    tema = ids["codes"]["Tema"]
    before = snapshot(project_path)
    stored_before = rows(project_path, f"SELECT id, is_codable, created_at, created_by FROM code WHERE id = '{tema}'")
    others = rows(project_path, f"SELECT * FROM code WHERE id <> '{tema}' ORDER BY id")

    result = edit_code(
        session, tema, expected=node(session, tema), name="Tema central", description="Definici\u00f3n", color=None
    )

    assert result == CodeChange(tema, True, result.backup) and result.backup is not None
    assert snapshot(project_path) == before  # codings, quotations, revisions: untouched
    assert rows(project_path, f"SELECT * FROM code WHERE id <> '{tema}' ORDER BY id") == others
    assert rows(project_path, f"SELECT id, is_codable, created_at, created_by FROM code WHERE id = '{tema}'") == (
        stored_before
    )
    edited = node(session, tema)
    assert (edited.name, edited.description, edited.color) == ("Tema central", "Definici\u00f3n", None)
    views = {v.quotation_id: v for v in quotations_by_document(session, ids["doc"])}
    assert [c.code_name for c in views[ids["q2"]].codings] == ["Afecto", "Tema central"]  # every coding shows it
    assert [v.quotation_id for v in coded_quotations(session, tema)] == [ids["q1"], ids["q2"]]
    target = tmp_path / "despues.csv"
    export_coded_quotations(session, target, ExportFormat.CSV)
    data = target.read_text(encoding="utf-8")
    assert data.count('"Tema central"') == 2 and '"Tema"' not in data
    for view in views.values():  # the export never rewrote a snapshot
        assert view.text_snapshot == TEXT[view.start : view.end]


def test_colour_is_set_changed_and_removed_and_description_updated(
    session: ProjectSession, write_source: WriteSource
) -> None:
    ids = build(session, write_source)
    tema = ids["codes"]["Tema"]
    for color in ("#1f77b4", "#ff7f0e", None):
        current = node(session, tema)
        edit_code(session, tema, expected=current, name=current.name, description="d", color=color)
        assert (node(session, tema).color, node(session, tema).description) == (color, "d")
    current = node(session, tema)
    unchanged = edit_code(session, tema, expected=current, name="Tema", description="d", color=None)
    assert unchanged == CodeChange(tema, False, None) and node(session, tema) == current  # nothing written


@pytest.mark.parametrize(
    ("change", "code", "reason"),
    [
        ({"name": ""}, ErrorCode.CONSTRAINT_VIOLATION, "empty"),
        ({"name": "Afecto"}, ErrorCode.DUPLICATE_NAME, None),  # a sibling's exact name
        ({"name": "a\x00b"}, ErrorCode.INVALID_TEXT_VALUE, "nul_character"),
        ({"color": "#FF0000"}, ErrorCode.CONSTRAINT_VIOLATION, None),  # colours are lowercase #rrggbb
        ({"color": "rojo"}, ErrorCode.CONSTRAINT_VIOLATION, None),
        ({"description": "x\x00"}, ErrorCode.INVALID_TEXT_VALUE, "nul_character"),
    ],
)
def test_invalid_edits_are_refused_before_any_backup_or_write(
    session: ProjectSession,
    write_source: WriteSource,
    project_path: Path,
    change: dict[str, Any],
    code: ErrorCode,
    reason: str | None,
) -> None:
    ids = build(session, write_source)
    tema = ids["codes"]["Tema"]
    current = node(session, tema)
    values = {"name": current.name, "description": current.description, "color": current.color} | change
    before = rows(project_path, "SELECT * FROM code ORDER BY id")
    backups = len(inspect_backups(project_path, lock=session._lock).backups)
    error = refused(lambda: edit_code(session, tema, expected=current, **values), code)
    if reason is not None:
        assert error.detail["reason"] == reason
    assert rows(project_path, "SELECT * FROM code ORDER BY id") == before
    assert len(inspect_backups(project_path, lock=session._lock).backups) == backups


def test_equal_names_are_allowed_under_different_parents(session: ProjectSession, write_source: WriteSource) -> None:
    ids = build(session, write_source)
    sub = ids["codes"]["Sub"]
    edit_code(session, sub, expected=node(session, sub), name="Tema", description="", color=None)  # not a sibling
    assert tree(session) == [(0, "Afecto"), (0, "Categoria"), (1, "Tema"), (0, "Tema")]


def test_a_stale_view_is_refused(session: ProjectSession, write_source: WriteSource, project_path: Path) -> None:
    ids = build(session, write_source)
    tema = ids["codes"]["Tema"]
    seen = node(session, tema)
    edit_code(session, tema, expected=seen, name="Uno", description="", color=None)
    before = rows(project_path, "SELECT * FROM code ORDER BY id")
    error = refused(
        lambda: edit_code(session, tema, expected=seen, name="Dos", description="", color=None),
        ErrorCode.REFERENCE_NOT_FOUND,
    )
    assert error.detail == {"entity": "code", "reason": "changed"}
    refused(lambda: move_code(session, tema, expected=seen, parent_id=None), ErrorCode.REFERENCE_NOT_FOUND)
    missing = CodeId("00000000-0000-4000-8000-000000000000")
    refused(
        lambda: edit_code(session, missing, expected=seen, name="x", description="", color=None),
        ErrorCode.REFERENCE_NOT_FOUND,
    )
    assert rows(project_path, "SELECT * FROM code ORDER BY id") == before


# --- hierarchy -------------------------------------------------------------------------------------------------------


def test_codes_are_created_and_moved_between_parents_and_back_to_the_root(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    ids = build(session, write_source)
    c = ids["codes"]
    hijo = create_code(session, "Hijo", parent_id=c["Sub"])  # three levels
    assert tree(session) == [(0, "Afecto"), (0, "Categoria"), (1, "Sub"), (2, "Hijo"), (0, "Tema")]
    codings = rows(project_path, "SELECT * FROM coding ORDER BY id")

    move_code(session, c["Tema"], expected=node(session, c["Tema"]), parent_id=c["Categoria"])  # a coded code
    assert tree(session) == [(0, "Afecto"), (0, "Categoria"), (1, "Sub"), (2, "Hijo"), (1, "Tema")]
    move_code(session, c["Sub"], expected=node(session, c["Sub"]), parent_id=c["Afecto"])  # moves with its subtree
    assert tree(session) == [(0, "Afecto"), (1, "Sub"), (2, "Hijo"), (0, "Categoria"), (1, "Tema")]
    move_code(session, c["Sub"], expected=node(session, c["Sub"]), parent_id=None)  # back to the root
    assert tree(session) == [(0, "Afecto"), (0, "Categoria"), (1, "Tema"), (0, "Sub"), (1, "Hijo")]
    assert node(session, hijo).parent_id == c["Sub"]
    assert rows(project_path, "SELECT * FROM coding ORDER BY id") == codings  # every coding kept, ids and all
    assert all(n.is_codable for n in code_hierarchy(session))  # gaining children never changes codability
    apply_code(session, ids["q1"], c["Categoria"])  # a parent that is codable can still be applied
    assert [v.quotation_id for v in coded_quotations(session, c["Tema"])] == [ids["q1"], ids["q2"]]


def test_self_parenting_cycles_and_unknown_parents_are_refused(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    ids = build(session, write_source)
    c = ids["codes"]
    hijo = create_code(session, "Hijo", parent_id=c["Sub"])
    before = rows(project_path, "SELECT * FROM code ORDER BY id")
    categoria = node(session, c["Categoria"])
    refused(
        lambda: move_code(session, c["Categoria"], expected=categoria, parent_id=c["Categoria"]),
        ErrorCode.CONSTRAINT_VIOLATION,
    )
    for below in (c["Sub"], hijo):  # its child and its grandchild
        error = refused(
            partial(move_code, session, c["Categoria"], expected=categoria, parent_id=below),
            ErrorCode.CONSTRAINT_VIOLATION,
        )
        assert error.detail["reason"] == "cycle"
    missing = CodeId("00000000-0000-4000-8000-000000000000")
    error = refused(
        lambda: move_code(session, c["Categoria"], expected=categoria, parent_id=missing),
        ErrorCode.REFERENCE_NOT_FOUND,
    )
    assert error.detail["entity"] == "parent_code"
    create_code(session, "Tema", parent_id=c["Categoria"])
    refused(  # a sibling with the same name already exists there
        lambda: move_code(session, c["Tema"], expected=node(session, c["Tema"]), parent_id=c["Categoria"]),
        ErrorCode.DUPLICATE_NAME,
    )
    after = rows(project_path, "SELECT * FROM code ORDER BY id")
    assert len(after) == len(before) + 1 and set(before) <= set(after)  # only the new code; nothing else changed


def test_a_non_codable_code_keeps_its_rules_when_moved(session: ProjectSession, write_source: WriteSource) -> None:
    ids = build(session, write_source)
    carpeta = create_code(session, "Carpeta", is_codable=False)
    tema = ids["codes"]["Tema"]
    move_code(session, tema, expected=node(session, tema), parent_id=carpeta)  # codable under non-codable: allowed
    move_code(session, carpeta, expected=node(session, carpeta), parent_id=ids["codes"]["Afecto"])
    assert not node(session, carpeta).is_codable and node(session, tema).is_codable
    refused(lambda: apply_code(session, ids["q1"], carpeta), ErrorCode.CODE_NOT_CODABLE)


def test_hierarchy_order_is_deterministic(session: ProjectSession, write_source: WriteSource) -> None:
    ids = build(session, write_source)
    for name in ("b", "B", "\u00e1", "a"):
        create_code(session, name, parent_id=ids["codes"]["Categoria"])
    names = [n.name for n in code_hierarchy(session) if n.parent_id == ids["codes"]["Categoria"]]
    assert names == sorted(names) == ["B", "Sub", "a", "b", "\u00e1"]  # exact code points, then id
    assert code_hierarchy(session) == code_hierarchy(session)


# --- backup and atomicity --------------------------------------------------------------------------------------------


def test_edits_and_moves_take_a_verified_destructive_backup_first(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    ids = build(session, write_source)
    tema = ids["codes"]["Tema"]
    result = edit_code(session, tema, expected=node(session, tema), name="Nuevo", description="", color=None)
    assert result.backup is BackupOutcome.CREATED
    entries = inspect_backups(project_path, lock=session._lock, verify_digests=True).backups
    destructive = [e for e in entries if e.record is not None and e.record.purpose is BackupPurpose.DESTRUCTIVE]
    assert len(destructive) == 1 and destructive[0].status == "recorded"
    assert session.ensure_pre_destructive_backup() is BackupOutcome.CREATED
    moved = move_code(session, tema, expected=node(session, tema), parent_id=ids["codes"]["Categoria"])
    assert moved.backup is BackupOutcome.REUSED  # a verified backup of exactly this state already existed


@pytest.mark.parametrize("operation", ["edit", "move"])
def test_a_failed_backup_refuses_the_change(
    session: ProjectSession,
    write_source: WriteSource,
    project_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
) -> None:
    ids = build(session, write_source)
    tema = ids["codes"]["Tema"]

    def no_space(*args: object, **kwargs: object) -> None:
        raise StorageError(ErrorCode.INSUFFICIENT_SPACE, detail={"reason": "backup_space"})

    monkeypatch.setattr(session_module, "create_verified_backup", no_space)
    before = rows(project_path, "SELECT * FROM code ORDER BY id")
    with pytest.raises(StorageError) as caught:
        if operation == "edit":
            edit_code(session, tema, expected=node(session, tema), name="Otro", description="", color=None)
        else:
            move_code(session, tema, expected=node(session, tema), parent_id=ids["codes"]["Categoria"])
    assert caught.value.code is ErrorCode.INSUFFICIENT_SPACE and caught.value.detail["reason"] == "pre_change_backup"
    assert rows(project_path, "SELECT * FROM code ORDER BY id") == before


def test_unlinking_stays_local_after_a_rename(session: ProjectSession, write_source: WriteSource) -> None:
    ids = build(session, write_source)
    tema = ids["codes"]["Tema"]
    edit_code(session, tema, expected=node(session, tema), name="Renombrado", description="", color=None)
    views = {v.quotation_id: v for v in quotations_by_document(session, ids["doc"])}
    coding = next(c for c in views[ids["q1"]].codings if c.code_id == tema)
    remove_coding(session, coding.coding_id, quotation_id=ids["q1"], code_id=tema)
    assert [v.quotation_id for v in coded_quotations(session, tema)] == [ids["q2"]]  # only q1 lost it
    assert node(session, tema).name == "Renombrado"  # the code itself is untouched by unlinking


def test_hierarchy_and_relationships_survive_reopening(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    ids = build(session, write_source)
    tema = ids["codes"]["Tema"]
    move_code(session, tema, expected=node(session, tema), parent_id=ids["codes"]["Categoria"])
    edit_code(session, tema, expected=node(session, tema), name="T", description="desc", color="#00ff00")
    hierarchy = code_hierarchy(session)
    quotations = quotations_by_document(session, ids["doc"])
    session.close()
    result = ProjectSession.open(project_path)
    assert isinstance(result, SessionOpened)
    with result.session as again:
        assert code_hierarchy(again) == hierarchy
        assert quotations_by_document(again, ids["doc"]) == quotations
