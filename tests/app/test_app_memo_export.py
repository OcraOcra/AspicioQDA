"""Application-level tests for Memos with Linked Evidence Markdown export (Milestone A12 / A12.1; D5)."""

import hashlib
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.app.commands import apply_code, create_code, create_quotation, import_text_document
from aspicioqda.app.memo_export import memo_export_snapshot
from aspicioqda.app.memos import MemoTarget, create_memo, link_memo
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.digests import sha256_bytes, sha256_text
from aspicioqda.domain.errors import AppError, ErrorCode, IntegrityError, StorageError, ValidationError
from aspicioqda.domain.ids import MemoId, new_id
from aspicioqda.interchange.memo_export import (
    NO_MEMO_BODY,
    MemoExportSummary,
    NothingToExportMemos,
    export_memos_markdown,
)
from aspicioqda.storage import repo
from aspicioqda.text.context import CONTEXT_WIDTH
from aspicioqda.text.graphemes import LOCATE_CAP

type WriteSource = Callable[[str, bytes], Path]

ACUTE = "\u0301"
ZWJ = "\U0001f469\u200d\U0001f4bb"
TEXT_MAIN = (
    f"Prefijo inicial con \U0001f600 y cafe{ACUTE}.\n"
    f"Cita central con {ZWJ} y ````bloques```` # no-titulo.\n"
    "Sufijo final del documento.\n"
)


def _insert_newer_revision(project_path: Path, document_id: str, new_text: str) -> str:
    """Insert a seq=2 revision directly via sqlite3 so existing seq=1 quotations become historical."""
    rev_id = new_id()
    raw_bytes = new_text.encode("utf-8")
    conn = sqlite3.connect(project_path, isolation_level=None)
    try:
        conn.execute(
            "INSERT INTO source_revision ("
            "id, document_id, seq, original_bytes, original_sha256, original_filename, source_format,"
            " extractor_version, encoding, had_bom, eol_style, text, text_sha256, cp_length, nfc_stable, created_at"
            ") VALUES (?, ?, 2, ?, ?, 'v2.txt', 'txt', NULL, 'utf-8', 0, 'LF', ?, ?, ?, 1, '2026-12-06T00:00:00.000Z')",
            (
                rev_id,
                document_id,
                raw_bytes,
                sha256_bytes(raw_bytes),
                new_text,
                sha256_text(new_text),
                len(new_text),
            ),
        )
    finally:
        conn.close()
    return rev_id


def test_empty_project_and_unknown_memo_id_write_nothing(session: ProjectSession, tmp_path: Path) -> None:
    target = tmp_path / "vacio.md"
    assert export_memos_markdown(session, target) == NothingToExportMemos()
    assert not target.exists()

    unknown = MemoId(new_id())
    with pytest.raises(ValidationError) as caught:
        export_memos_markdown(session, tmp_path / "uno.md", memo_id=unknown)
    assert caught.value.code is ErrorCode.REFERENCE_NOT_FOUND
    assert caught.value.detail == {"entity": "memo"}
    assert caught.value.entity_ids == (unknown,)
    assert not (tmp_path / "uno.md").exists()

    with pytest.raises(ValidationError) as bad_id:
        export_memos_markdown(session, tmp_path / "bad.md", memo_id=MemoId("NOT-A-UUID"))
    assert bad_id.value.code is ErrorCode.CONSTRAINT_VIOLATION
    assert bad_id.value.detail == {"field": "memo_id", "reason": "id_format"}


def test_single_vs_all_memos_project_vs_linked_and_evidence_order(
    session: ProjectSession, project_path: Path, write_source: WriteSource, tmp_path: Path
) -> None:
    doc_a = import_text_document(session, write_source("entrevista_a.txt", TEXT_MAIN.encode("utf-8"))).document_id
    doc_b = import_text_document(session, write_source("entrevista_b.txt", b"Texto breve.\n")).document_id

    cat = create_code(session, "Categor\u00eda", is_codable=False)
    child = create_code(session, "Tema *central*", parent_id=cat, color="#1f77b4")
    alpha = create_code(session, "Alfa")

    q_start = TEXT_MAIN.index("Cita central")
    q_end = TEXT_MAIN.index("# no-titulo.") + len("# no-titulo.")
    q_main = create_quotation(session, doc_a, q_start, q_end, comment="Nota *de* cita\nl\u00ednea 2").quotation_id
    apply_code(session, q_main, child)
    apply_code(session, q_main, alpha)

    # Memo 1: project memo (no links), empty body
    m_proj = create_memo(session, "Reflexi\u00f3n #1 *general*", "")
    time.sleep(0.005)
    # Memo 2: linked memo with literal "(sin texto)" body collision guard + all 3 evidence kinds
    m_linked = create_memo(session, "An\u00e1lisis\nen dos l\u00edneas", NO_MEMO_BODY)
    link_memo(session, m_linked, MemoTarget.code(child))
    link_memo(session, m_linked, MemoTarget.quotation(q_main))
    link_memo(session, m_linked, MemoTarget.document(doc_b))
    link_memo(session, m_linked, MemoTarget.document(doc_a))

    # Export all memos
    all_target = tmp_path / "todos.md"
    summary = export_memos_markdown(session, all_target)
    assert isinstance(summary, MemoExportSummary)
    assert (summary.memos, summary.project_memos, summary.linked_memos) == (2, 1, 1)
    assert (summary.document_links, summary.quotation_links, summary.code_links) == (2, 1, 1)

    raw_bytes = all_target.read_bytes()
    assert summary.size == len(raw_bytes) and summary.sha256 == hashlib.sha256(raw_bytes).hexdigest()
    assert not raw_bytes.startswith(b"\xef\xbb\xbf") and b"\r" not in raw_bytes
    md = raw_bytes.decode("utf-8")

    # Zero user text in any Markdown heading
    headings = [line for line in md.split("\n") if line.startswith("#")]
    for secret in ("Reflexi\u00f3n", "An\u00e1lisis", "entrevista_a", "Tema", "Cita central", "Participante 7"):
        assert all(secret not in h for h in headings)

    # Project memo vs linked memo classifications
    assert "- Clasificaci\u00f3n: Memo de proyecto" in md
    assert "Sin evidencias vinculadas (memo de proyecto)." in md
    assert "- Clasificaci\u00f3n: Memo vinculado" in md

    # Empty body prints NO_MEMO_BODY un-fenced, whereas literal "(sin texto)" body IS fenced
    assert f"### Texto del memo 1\n\n{NO_MEMO_BODY}\n" in md
    assert f"### Texto del memo 2\n\n```text\n{NO_MEMO_BODY}\n```" in md

    # Strict evidence order inside memo 2: Documents -> Quotations -> Codes
    pos_docs = md.index("#### Documentos vinculados (2)")
    pos_quos = md.index("#### Citas vinculadas (1)")
    pos_codes = md.index("#### C\u00f3digos vinculados (1)")
    assert pos_docs < pos_quos < pos_codes

    # Quotation snapshot fenced with 5 backticks (content has 4), clearly separated from before/after context
    expected_snapshot = TEXT_MAIN[q_start:q_end]
    assert f"`````text\n{expected_snapshot}\n`````" in md
    assert f"Contexto anterior de la cita vinculada 2.1:\n\n```text\n{TEXT_MAIN[:q_start]}\n```" in md
    assert f"Contexto posterior de la cita vinculada 2.1:\n\n```text\n{TEXT_MAIN[q_end:]}\n```" in md
    # Applied codes sorted by (code_name, code_id, coding_id): Alfa before Tema *central*
    assert md.index("Alfa") < md.index("Tema \\*central\\*")
    # Linked code shows root-to-code path and color
    assert "Categor\u00eda > Tema \\*central\\*" in md and "`#1f77b4`" in md

    # Single-memo export exports only memo 2
    one_target = tmp_path / "solo_uno.md"
    one_summary = export_memos_markdown(session, one_target, memo_id=m_linked)
    assert isinstance(one_summary, MemoExportSummary) and one_summary.memos == 1
    one_md = one_target.read_text(encoding="utf-8")
    assert "## Memo 1 de 1" in one_md and str(m_linked) in one_md and str(m_proj) not in one_md

    # Byte-identical before close and after reopen
    session.close()
    reopened = ProjectSession.open(project_path)
    assert isinstance(reopened, SessionOpened)
    try:
        reopen_target = tmp_path / "reopen.md"
        export_memos_markdown(reopened.session, reopen_target)
        assert reopen_target.read_bytes() == raw_bytes
    finally:
        reopened.session.close()


def test_historical_revision_split_cluster_and_capped_context(
    session: ProjectSession, project_path: Path, write_source: WriteSource, tmp_path: Path
) -> None:
    # Document with a huge combining-mark cluster exceeding LOCATE_CAP on both sides of CONTEXT_WIDTH
    marks = ACUTE * (LOCATE_CAP * 2 + CONTEXT_WIDTH * 2 + 100)
    capped_text = f"inicio a{marks} fin"
    doc_cap = import_text_document(session, write_source("capped.txt", capped_text.encode("utf-8"))).document_id
    # Quotation deep inside the giant combining-mark cluster (both context sides UNAVAILABLE, boundaries UNDETERMINED)
    mid = len(capped_text) // 2
    q_cap = create_quotation(session, doc_cap, mid, mid + 10).quotation_id

    # Document whose quotation becomes historical after a seq=2 revision is added
    v1_text = f"Antes v1 cafe{ACUTE} centro v1 Despues v1.\n"
    doc_hist = import_text_document(session, write_source("hist.txt", v1_text.encode("utf-8"))).document_id
    # Split-cluster quotation: starts after 'e', before combining acute
    split_start = v1_text.index("cafe") + 4
    split_end = v1_text.index("centro") + len("centro")
    q_hist = create_quotation(session, doc_hist, split_start, split_end).quotation_id
    _insert_newer_revision(project_path, doc_hist, "Texto completamente distinto en revision 2.\n")

    m_id = create_memo(session, "Memo hist\u00f3rico", "Cuerpo normal")
    link_memo(session, m_id, MemoTarget.quotation(q_hist))
    link_memo(session, m_id, MemoTarget.quotation(q_cap))

    target = tmp_path / "hist.md"
    export_memos_markdown(session, target, memo_id=m_id)
    md = target.read_text(encoding="utf-8")

    # Historical revision labeled explicitly and cut from revision 1 (NOT revision 2)
    assert "Revisi\u00f3n anterior (n.\u00ba 1)" in md
    assert "Antes v1 cafe" in md
    assert "Texto completamente distinto" not in md
    # Split cluster flagged honestly
    assert "inicio divide grafema; fin no divide grafema" in md
    # Capped cluster reports unavailable / undetermined honestly
    assert "no disponible (l\u00edmite de segmentaci\u00f3n alcanzado)" in md
    assert "sin determinar" in md


def test_tampered_snapshot_hash_and_damaged_hierarchy_fail_closed_content_free(
    session: ProjectSession, project_path: Path, write_source: WriteSource, tmp_path: Path
) -> None:
    doc = import_text_document(session, write_source("d.txt", b"Secreto confidencial entrevista")).document_id
    q = create_quotation(session, doc, 0, 7).quotation_id
    root = create_code(session, "RaizSecreta")
    child = create_code(session, "HijoSecreto", parent_id=root)
    m = create_memo(session, "TituloSecretoMemo", "CuerpoSecretoMemo")
    link_memo(session, m, MemoTarget.quotation(q))
    link_memo(session, m, MemoTarget.code(child))

    # 1. Tamper quotation snapshot -> SNAPSHOT_MISMATCH
    raw = sqlite3.connect(project_path, isolation_level=None)
    try:
        orig_snap = raw.execute("SELECT text_snapshot FROM quotation WHERE id = ?", (q,)).fetchone()[0]
        raw.execute("UPDATE quotation SET text_snapshot = 'XXXXXXX' WHERE id = ?", (q,))
    finally:
        raw.close()
    with pytest.raises(IntegrityError) as snap_err:
        export_memos_markdown(session, tmp_path / "bad_snap.md")
    assert snap_err.value.code is ErrorCode.SNAPSHOT_MISMATCH
    assert not (tmp_path / "bad_snap.md").exists()
    for secret in ("Secreto", "TituloSecretoMemo", "CuerpoSecretoMemo", "Participante 7"):
        assert secret not in str(snap_err.value)

    # Restore snapshot, tamper revision_text_sha256 -> REVISION_MISMATCH
    raw = sqlite3.connect(project_path, isolation_level=None)
    try:
        orig_hash = raw.execute("SELECT revision_text_sha256 FROM quotation WHERE id = ?", (q,)).fetchone()[0]
        raw.execute(
            "UPDATE quotation SET text_snapshot = ?, revision_text_sha256 = ? WHERE id = ?", (orig_snap, "0" * 64, q)
        )
    finally:
        raw.close()
    with pytest.raises(IntegrityError) as hash_err:
        export_memos_markdown(session, tmp_path / "bad_hash.md")
    assert hash_err.value.code is ErrorCode.REVISION_MISMATCH
    assert not (tmp_path / "bad_hash.md").exists()

    # Restore hash, corrupt code hierarchy (cycle) -> INVALID_STORED_RECORD / code_hierarchy
    raw = sqlite3.connect(project_path, isolation_level=None)
    try:
        raw.execute("UPDATE quotation SET revision_text_sha256 = ? WHERE id = ?", (orig_hash, q))
        raw.execute("UPDATE code SET parent_id = ? WHERE id = ?", (child, root))
    finally:
        raw.close()
    with pytest.raises(IntegrityError) as hier_err:
        export_memos_markdown(session, tmp_path / "bad_hier.md")
    assert hier_err.value.code is ErrorCode.INVALID_STORED_RECORD
    assert hier_err.value.detail["reason"] == "code_hierarchy"
    assert not (tmp_path / "bad_hier.md").exists()


def test_single_read_transaction_and_destination_guards(
    session: ProjectSession,
    project_path: Path,
    write_source: WriteSource,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    m = create_memo(session, "Original", "Texto")
    outsider = sqlite3.connect(project_path, timeout=0, isolation_level=None)
    attempts: list[str] = []
    real_list_links = repo.list_links_for_memos

    def interleaving(read: Any, memo_ids: Any, **kwargs: Any) -> Any:
        if not attempts:
            outsider.execute("BEGIN IMMEDIATE")
            outsider.execute("UPDATE memo SET title = 'Modificado' WHERE id = ?", (m,))
            try:
                outsider.execute("COMMIT")
                attempts.append("committed")
            except sqlite3.OperationalError:
                outsider.execute("ROLLBACK")
                attempts.append("blocked")
        return real_list_links(read, memo_ids, **kwargs)

    monkeypatch.setattr(repo, "list_links_for_memos", interleaving)
    try:
        snap = memo_export_snapshot(session)
    finally:
        monkeypatch.undo()
        outsider.close()
    assert attempts == ["blocked"] and snap.memos[0].title == "Original"

    # Overwrite, wrong suffix, and backup folder refused
    existing = tmp_path / "existe.md"
    existing.write_text("previo", encoding="utf-8")
    with pytest.raises(StorageError) as e_exists:
        export_memos_markdown(session, existing)
    assert e_exists.value.code is ErrorCode.ALREADY_EXISTS and existing.read_text(encoding="utf-8") == "previo"

    with pytest.raises(AppError) as e_suffix:
        export_memos_markdown(session, tmp_path / "mal.txt")
    assert e_suffix.value.code is ErrorCode.INVALID_FILE_NAME

    backup_dir = Path(f"{project_path}.backups")
    backup_dir.mkdir(exist_ok=True)
    with pytest.raises(ValidationError) as e_backup:
        export_memos_markdown(session, backup_dir / "mal.md")
    assert e_backup.value.code is ErrorCode.INVALID_FILE_NAME
