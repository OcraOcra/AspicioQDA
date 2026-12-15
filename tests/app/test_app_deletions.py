"""Safe deletion commands for documents, quotations and codes (Tier A A5/A6; schema v3).

Synthetic data only. Verifies exact impact counts, explicit cascade/unlinking, stale refusal before any backup, backup
failure refusal, child re-parenting, duplicate-name refusal and preservation of unrelated entities and source bytes.
"""

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.app import session as session_module
from aspicioqda.app.attributes import create_attribute, set_document_attributes
from aspicioqda.app.commands import (
    apply_code,
    code_deletion_impact,
    create_code,
    create_quotation,
    delete_code,
    delete_document,
    delete_quotation,
    document_deletion_impact,
    edit_code,
    edit_quotation_comment,
    import_text_document,
    quotation_deletion_impact,
)
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.memos import MemoTarget, create_memo, get_memo, link_memo, list_memos
from aspicioqda.app.queries import (
    code_hierarchy,
    current_revision_text,
    list_documents,
    quotations_by_document,
)
from aspicioqda.app.session import BackupOutcome, ProjectSession, session_store
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.errors import AppError, ErrorCode, StorageError
from aspicioqda.domain.ids import CodeId, DocumentId, QuotationId
from aspicioqda.storage.backup import inspect_backups

type WriteSource = Callable[[str, bytes], Path]


def raw_query(path: Path, sql: str, parameters: tuple[object, ...] = ()) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute(sql, parameters).fetchall())
    finally:
        conn.close()


def table_count(path: Path, table: str) -> int:
    return int(raw_query(path, f"SELECT count(*) FROM {table}")[0][0])


def backup_count(path: Path, session: ProjectSession) -> int:
    return len(inspect_backups(path, lock=session._lock).backups)


class World:
    def __init__(self, session: ProjectSession, path: Path, write_source: WriteSource) -> None:
        self.session = session
        self.path = path
        file_a = write_source("entrevista_a.txt", b"alpha beta gamma delta epsilon")
        file_b = write_source("entrevista_b.txt", b"uno dos tres cuatro")
        self.doc_a = import_text_document(session, file_a).document_id
        self.doc_b = import_text_document(session, file_b).document_id
        self.q1 = create_quotation(session, self.doc_a, 0, 5).quotation_id
        self.q2 = create_quotation(session, self.doc_a, 6, 10).quotation_id
        self.q3 = create_quotation(session, self.doc_b, 0, 3).quotation_id
        self.code_root = create_code(session, "Tema")
        self.code_child = create_code(session, "Subtema", parent_id=self.code_root)
        self.code_grandchild = create_code(session, "Detalle", parent_id=self.code_child)
        apply_code(session, self.q1, self.code_root)
        apply_code(session, self.q1, self.code_child)
        apply_code(session, self.q2, self.code_root)
        apply_code(session, self.q3, self.code_grandchild)
        self.group = create_document_group(session, "Norte")
        set_group_members(session, self.group, expected_members=(), members=[self.doc_a, self.doc_b])
        self.attribute = create_attribute(session, "Sector", AttributeType.TEXT)
        set_document_attributes(session, self.doc_a, expected_values={}, changes={self.attribute: "Rural"})
        set_document_attributes(session, self.doc_b, expected_values={}, changes={self.attribute: "Urbano"})
        self.m1 = create_memo(session, "Memo 1", "texto uno")
        self.m2 = create_memo(session, "Memo 2", "texto dos")
        self.m3 = create_memo(session, "Memo 3", "texto tres")
        link_memo(session, self.m1, MemoTarget.document(DocumentId(self.doc_a)))
        link_memo(session, self.m1, MemoTarget.quotation(QuotationId(self.q1)))
        link_memo(session, self.m1, MemoTarget.code(CodeId(self.code_root)))
        link_memo(session, self.m2, MemoTarget.quotation(QuotationId(self.q2)))
        link_memo(session, self.m2, MemoTarget.document(DocumentId(self.doc_b)))


def refused(action: Callable[[], object], code: ErrorCode) -> AppError:
    with pytest.raises(AppError) as caught:
        action()
    assert caught.value.code is code, str(caught.value)
    return caught.value


def test_code_deletion_impact_reparents_children_unlinks_and_preserves_quotations_and_memos(
    session: ProjectSession, project_path: Path, write_source: WriteSource
) -> None:
    world = World(session, project_path, write_source)
    impact = code_deletion_impact(session, world.code_root)
    # root has 2 codings (q1, q2), 1 direct child (Subtema), and 1 memo link (m1 -> root).
    assert (impact.name, impact.codings, impact.child_codes, impact.memo_links) == ("Tema", 2, 1, 1)
    original_text = current_revision_text(session, world.doc_a).text
    result = delete_code(session, world.code_root, expected=impact)
    assert (result.removed_codings, result.reparented_children, result.removed_memo_links) == (2, 1, 1)
    assert result.backup in {BackupOutcome.CREATED, BackupOutcome.REUSED}

    hierarchy = {node.code_id: node for node in code_hierarchy(session)}
    assert world.code_root not in hierarchy
    assert hierarchy[world.code_child].parent_id is None  # re-parented to root
    assert hierarchy[world.code_grandchild].parent_id == world.code_child  # descendant stays under its parent
    # q1 keeps its child coding; q2 becomes uncoded; quotations/source text/memos are preserved.
    views = {v.quotation_id: v for v in quotations_by_document(session, world.doc_a)}
    assert [c.code_name for c in views[world.q1].codings] == ["Subtema"]
    assert views[world.q2].codings == ()
    assert current_revision_text(session, world.doc_a).text == original_text
    assert [memo.title for memo in list_memos(session)] == ["Memo 1", "Memo 2", "Memo 3"]
    memo1 = get_memo(session, world.m1)
    assert {link.target_kind for link in memo1.links} == {"document", "quotation"}
    assert table_count(project_path, "source_revision") == 2


def test_quotation_deletion_removes_codings_and_memo_links_but_preserves_document_and_entities(
    session: ProjectSession, project_path: Path, write_source: WriteSource
) -> None:
    world = World(session, project_path, write_source)
    impact = quotation_deletion_impact(session, world.q1)
    assert (impact.codings, impact.memo_links) == (2, 1)
    result = delete_quotation(session, world.q1, expected=impact)
    assert (result.removed_codings, result.removed_memo_links) == (2, 1)
    assert result.backup in {BackupOutcome.CREATED, BackupOutcome.REUSED}

    remaining = [v.quotation_id for v in quotations_by_document(session, world.doc_a)]
    assert remaining == [world.q2]
    assert current_revision_text(session, world.doc_a).text == "alpha beta gamma delta epsilon"
    assert table_count(project_path, "source_revision") == 2
    assert len(list_documents(session)) == 2
    memo1 = get_memo(session, world.m1)
    assert {link.target_kind for link in memo1.links} == {"document", "code"}
    assert len(code_hierarchy(session)) == 3
    assert len(list_memos(session)) == 3


def test_document_deletion_exact_impact_and_preservation(
    session: ProjectSession, project_path: Path, write_source: WriteSource
) -> None:
    world = World(session, project_path, write_source)
    impact = document_deletion_impact(session, world.doc_a)
    assert impact.name == "entrevista_a"
    assert (
        impact.quotations,
        impact.codings,
        impact.memo_links,
        impact.group_memberships,
        impact.attribute_values,
        impact.revisions,
    ) == (2, 3, 3, 1, 1, 1)
    result = delete_document(session, world.doc_a, expected=impact)
    assert (
        result.removed_quotations,
        result.removed_codings,
        result.removed_memo_links,
        result.removed_group_memberships,
        result.removed_attribute_values,
        result.removed_revisions,
    ) == (2, 3, 3, 1, 1, 1)
    assert result.backup in {BackupOutcome.CREATED, BackupOutcome.REUSED}

    assert [doc.document_id for doc in list_documents(session)] == [world.doc_b]
    assert [v.quotation_id for v in quotations_by_document(session, world.doc_b)] == [world.q3]
    assert table_count(project_path, "source_revision") == 1
    assert table_count(project_path, "memo") == 3
    assert len(code_hierarchy(session)) == 3
    memo1 = get_memo(session, world.m1)
    assert {link.target_kind for link in memo1.links} == {"code"}
    memo2 = get_memo(session, world.m2)
    assert {link.target_kind for link in memo2.links} == {"document"}
    assert {link.target_id for link in memo2.links} == {DocumentId(world.doc_b)}
    # Group and attribute definitions remain; only the deleted document's rows are gone.
    assert raw_query(project_path, "SELECT name FROM document_group") == [("Norte",)]
    assert raw_query(project_path, "SELECT count(*) FROM document_group_member") == [(1,)]
    assert raw_query(project_path, "SELECT name FROM attribute") == [("Sector",)]
    assert raw_query(project_path, "SELECT count(*) FROM document_attribute_value") == [(1,)]


def test_stale_impacts_are_refused_before_any_backup_or_write(
    session: ProjectSession, project_path: Path, write_source: WriteSource
) -> None:
    world = World(session, project_path, write_source)

    code_impact = code_deletion_impact(session, world.code_root)
    apply_code(session, world.q3, world.code_root)  # counts changed after the preview
    before = backup_count(project_path, session)
    error = refused(lambda: delete_code(session, world.code_root, expected=code_impact), ErrorCode.REFERENCE_NOT_FOUND)
    assert error.detail == {"entity": "code", "reason": "changed"}
    assert backup_count(project_path, session) == before
    assert world.code_root in {node.code_id for node in code_hierarchy(session)}

    quotation_impact = quotation_deletion_impact(session, world.q1)
    view = next(v for v in quotations_by_document(session, world.doc_a) if v.quotation_id == world.q1)
    edit_quotation_comment(session, world.q1, expected=view, comment="comentario nuevo")
    before = backup_count(project_path, session)
    error = refused(
        lambda: delete_quotation(session, world.q1, expected=quotation_impact), ErrorCode.REFERENCE_NOT_FOUND
    )
    assert error.detail == {"entity": "quotation", "reason": "changed"}
    assert backup_count(project_path, session) == before

    document_impact = document_deletion_impact(session, world.doc_a)
    create_quotation(session, world.doc_a, 11, 16)
    before = backup_count(project_path, session)
    error = refused(
        lambda: delete_document(session, world.doc_a, expected=document_impact), ErrorCode.REFERENCE_NOT_FOUND
    )
    assert error.detail == {"entity": "document", "reason": "changed"}
    assert backup_count(project_path, session) == before
    assert len(list_documents(session)) == 2


@pytest.mark.parametrize("kind", ["code", "quotation", "document"])
def test_backup_failure_refuses_deletion_and_changes_nothing(
    session: ProjectSession,
    project_path: Path,
    write_source: WriteSource,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    world = World(session, project_path, write_source)

    def no_space(*args: object, **kwargs: object) -> None:
        raise StorageError(ErrorCode.INSUFFICIENT_SPACE, detail={"reason": "backup_space"})

    monkeypatch.setattr(session_module, "create_verified_backup", no_space)
    if kind == "code":
        code_impact = code_deletion_impact(session, world.code_root)
        error = refused(
            lambda: delete_code(session, world.code_root, expected=code_impact), ErrorCode.INSUFFICIENT_SPACE
        )
    elif kind == "quotation":
        quotation_impact = quotation_deletion_impact(session, world.q1)
        error = refused(
            lambda: delete_quotation(session, world.q1, expected=quotation_impact), ErrorCode.INSUFFICIENT_SPACE
        )
    else:
        document_impact = document_deletion_impact(session, world.doc_a)
        error = refused(
            lambda: delete_document(session, world.doc_a, expected=document_impact), ErrorCode.INSUFFICIENT_SPACE
        )
    assert error.detail.get("reason") == "pre_change_backup"
    assert len(list_documents(session)) == 2
    assert [v.quotation_id for v in quotations_by_document(session, world.doc_a)] == [world.q1, world.q2]
    assert len(code_hierarchy(session)) == 3
    assert len(list_memos(session)) == 3


def test_code_deletion_refuses_duplicate_sibling_name_before_backup(
    session: ProjectSession, project_path: Path, write_source: WriteSource
) -> None:
    world = World(session, project_path, write_source)
    create_code(session, "Subtema")  # root-level sibling with the same name as root's direct child
    impact = code_deletion_impact(session, world.code_root)
    before = backup_count(project_path, session)
    error = refused(lambda: delete_code(session, world.code_root, expected=impact), ErrorCode.DUPLICATE_NAME)
    assert error.detail.get("entity") == "code"
    assert backup_count(project_path, session) == before
    assert world.code_root in {node.code_id for node in code_hierarchy(session)}


def test_code_edit_changes_modified_at_and_invalidates_a_previous_impact(
    session: ProjectSession, project_path: Path, write_source: WriteSource
) -> None:
    world = World(session, project_path, write_source)
    impact = code_deletion_impact(session, world.code_root)
    node = next(n for n in code_hierarchy(session) if n.code_id == world.code_root)
    edit_code(session, world.code_root, expected=node, name="Tema renombrado", description="", color=None)
    refused(lambda: delete_code(session, world.code_root, expected=impact), ErrorCode.REFERENCE_NOT_FOUND)
    # The updated view is accepted and the explicit result reports its backup.
    fresh = code_deletion_impact(session, world.code_root)
    result = delete_code(session, world.code_root, expected=fresh)
    assert result.backup in {BackupOutcome.CREATED, BackupOutcome.REUSED}
    store, _author = session_store(session)
    with store.read() as read:
        assert read.query("SELECT count(*) FROM coding WHERE code_id = ?", (CodeId(world.code_root),))[0][0] == 0
