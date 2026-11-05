"""Stage 5.9: the read-only codebook export (snapshot, plain text, Markdown, CSV, safe publication).

Synthetic projects only. The parsers below follow the documented format rules (``interchange.codebook`` module
docstring), so they also check that those rules suffice to recover every stored value exactly.
"""

import csv
import errno
import hashlib
import io
import os
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.app.commands import (
    apply_code,
    create_code,
    create_quotation,
    edit_code,
    import_text_document,
    move_code,
)
from aspicioqda.app.exports import codebook_export
from aspicioqda.app.queries import code_hierarchy
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.errors import AppError, ErrorCode, IntegrityError, StorageError
from aspicioqda.domain.ids import CodeId
from aspicioqda.interchange.codebook import (
    CODEBOOK_COLUMNS,
    NO_DESCRIPTION,
    CodebookSummary,
    EmptyCodebook,
    export_codebook,
)
from aspicioqda.interchange.coded_quotations import FORMULA_GUARD, ExportFormat
from aspicioqda.storage import repo

type WriteSource = Callable[[str, bytes], Path]

DELIMITER_LIKE = "----- FIN DEL CONTENIDO -----"


def rows(path: Path, sql: str, parameters: tuple[object, ...] = ()) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute(sql, parameters).fetchall())
    finally:
        conn.close()


def build(session: ProjectSession, write_source: WriteSource) -> dict[str, CodeId]:
    """Roots, three levels, a non-codable category, equal names under different parents, codes without codings,
    multi-line and delimiter-like descriptions, Unicode and Markdown-special names, formula-like names."""
    doc = import_text_document(session, write_source("e.txt", b"zafiro rubi ambar onix jade")).document_id
    c: dict[str, CodeId] = {}
    c["cat"] = create_code(session, "Categor\u00eda", is_codable=False, description="Agrupa\nvarios temas\n")
    c["tema"] = create_code(session, "Tema *x* `y`", parent_id=c["cat"], color="#1f77b4", description="una l\u00ednea")
    c["sub"] = create_code(session, "=Riesgo", parent_id=c["tema"], description=DELIMITER_LIKE)
    c["igual_a"] = create_code(session, "Igual", parent_id=c["cat"])
    c["libre"] = create_code(session, "Libre \U0001f600 cafe\u0301", description=" espacios ")
    c["igual_b"] = create_code(session, "Igual", parent_id=c["libre"])
    c["mas"] = create_code(session, "+Total", description=NO_DESCRIPTION)
    c["arroba"] = create_code(session, "@menci\u00f3n")
    c["tab"] = create_code(session, "\tTabulado")
    q1 = create_quotation(session, doc, 0, 3).quotation_id
    q2 = create_quotation(session, doc, 4, 7).quotation_id
    for quotation, code in ((q1, "tema"), (q2, "tema"), (q1, "sub"), (q2, "igual_b")):
        apply_code(session, quotation, c[code])
    return c


def export(session: ProjectSession, folder: Path, fmt: ExportFormat, name: str = "libro") -> bytes:
    target = folder / f"{name}.{fmt.value}"
    outcome = export_codebook(session, target, fmt)
    assert isinstance(outcome, CodebookSummary)
    data = target.read_bytes()
    assert outcome.size == len(data) and outcome.sha256 == hashlib.sha256(data).hexdigest()
    return data


def csv_rows(data: bytes) -> list[dict[str, str]]:
    """Rows with the formula guard removed exactly where ``celdas_protegidas`` says it was added."""
    parsed = list(csv.DictReader(io.StringIO(data.decode("utf-8"), newline="")))
    for row in parsed:
        for column in filter(None, row["celdas_protegidas"].split(";")):
            assert row[column].startswith(FORMULA_GUARD)
            row[column] = row[column][len(FORMULA_GUARD) :]
    return parsed


def stored_codes(path: Path) -> dict[str, tuple[Any, ...]]:
    return {
        r[0]: r
        for r in rows(
            path, "SELECT id, parent_id, name, description, color, is_codable, created_at, modified_at FROM code"
        )
    }


# --- contract --------------------------------------------------------------------------------------------------------


def test_every_code_is_one_csv_row_with_exact_stored_values(
    session: ProjectSession, write_source: WriteSource, project_path: Path, tmp_path: Path
) -> None:
    build(session, write_source)
    data = export(session, tmp_path, ExportFormat.CSV)
    assert not data.startswith(b"\xef\xbb\xbf") and data.endswith(b"\r\n")  # UTF-8 without BOM, CRLF records
    parsed = csv_rows(data)
    assert list(parsed[0]) == list(CODEBOOK_COLUMNS)
    stored = stored_codes(project_path)
    assert len(parsed) == len(stored)  # every code: categories and codes without codings too
    counts = dict(rows(project_path, "SELECT code_id, count(*) FROM coding GROUP BY code_id"))
    seen: set[str] = set()
    for row in parsed:
        code_id, parent_id, name, description, color, codable, created_at, modified_at = stored[row["codigo_id"]]
        assert row["codigo_superior_id"] == (parent_id or "")
        assert (row["codigo_nombre"], row["descripcion"], row["color"]) == (name, description, color or "")
        assert row["aplicable"] == ("s\u00ed" if codable else "no")
        assert (row["creado_en"], row["modificado_en"]) == (created_at, modified_at)
        assert row["codificaciones_directas"] == str(counts.get(code_id, 0))  # direct only, never subcodes'
        assert not parent_id or parent_id in seen  # a parent always precedes its subcodes: rebuildable
        seen.add(code_id)
    by_name = {r["codigo_nombre"]: r for r in parsed}
    assert by_name["Categor\u00eda"]["codificaciones_directas"] == "0"  # its descendants' codings are not added
    assert by_name["Categor\u00eda"]["aplicable"] == "no" and by_name["Categor\u00eda"]["subcodigos_directos"] == "2"
    assert [r["nivel"] for r in parsed if r["codigo_nombre"] == "=Riesgo"] == ["3"]
    assert sum(r["codigo_nombre"] == "Igual" for r in parsed) == 2  # equal names under different parents


def test_order_matches_the_hierarchy_and_numbers_name_positions(
    session: ProjectSession, write_source: WriteSource
) -> None:
    build(session, write_source)
    snapshot = codebook_export(session)
    assert [c.code_id for c in snapshot.codes] == [n.code_id for n in code_hierarchy(session)]
    assert [c.depth for c in snapshot.codes] == [n.depth for n in code_hierarchy(session)]
    numbers = {c.code_id: c.number for c in snapshot.codes}
    for c in snapshot.codes:
        if c.parent_id is not None:
            assert c.number.rsplit(".", 1)[0] == numbers[c.parent_id] and c.depth == c.number.count(".")


def test_csv_formula_guard_is_explicit_and_reversible(
    session: ProjectSession, write_source: WriteSource, tmp_path: Path
) -> None:
    build(session, write_source)
    raw = list(csv.DictReader(io.StringIO(export(session, tmp_path, ExportFormat.CSV).decode(), newline="")))
    guarded = {r["codigo_nombre"]: r["celdas_protegidas"] for r in raw if r["celdas_protegidas"]}
    assert guarded == {
        "'=Riesgo": "codigo_nombre;descripcion",
        "'+Total": "codigo_nombre",
        "'@menci\u00f3n": "codigo_nombre",
        "'\tTabulado": "codigo_nombre",
    }
    outcome = export_codebook(session, tmp_path / "otra.csv", ExportFormat.CSV)
    assert isinstance(outcome, CodebookSummary) and outcome.protected_cells == 5


def test_markdown_and_text_keep_names_and_descriptions_exactly(
    session: ProjectSession, write_source: WriteSource, tmp_path: Path
) -> None:
    c = build(session, write_source)
    sub_number = next(code.number for code in codebook_export(session).codes if code.code_id == c["sub"])
    md = export(session, tmp_path, ExportFormat.MARKDOWN).decode("utf-8")
    assert "- Nombre: Tema \\*x\\* \\`y\\`" in md  # inline names are escaped, not interpreted
    assert "```text\nAgrupa\nvarios temas\n\n```" in md  # a multi-line description, exactly, plus one LF
    assert f"```text\n{NO_DESCRIPTION}\n```" in md  # a description equal to the empty marker is fenced
    assert "```text\n espacios \n```" in md
    headings = [line for line in md.split("\n") if line.startswith("#")]
    assert all(
        h.startswith(("# Libro", "## ", "### C\u00f3digo", "#### C\u00f3digo", "##### C\u00f3digo")) for h in headings
    )
    assert f"##### C\u00f3digo {sub_number} (nivel 3)" in md  # deeper levels get deeper headings; no user text in them
    text = export(session, tmp_path, ExportFormat.TEXT).decode("utf-8")
    start, end = "----- INICIO DEL CONTENIDO #1 -----", "----- FIN DEL CONTENIDO #1 -----"  # the plain pair is taken
    assert f"    {start}\n    {end}\n" in text  # the header names the pair in use
    assert f"\n      Descripci\u00f3n: {DELIMITER_LIKE}\n" in text  # one line: inline, never a whole line
    assert f"{start}\nAgrupa\nvarios temas\n\n{end}" in text
    assert "    Nombre: Tema *x* `y`" in text  # level 2: indented two more spaces
    assert "  Nombre: Libre \U0001f600 cafe\u0301" in text  # emoji and combining mark as stored
    assert "\r" not in text and "\r" not in md


def test_quotation_text_is_never_part_of_the_codebook(
    session: ProjectSession, write_source: WriteSource, tmp_path: Path
) -> None:
    build(session, write_source)
    for fmt in ExportFormat:
        assert b"zafiro" not in export(session, tmp_path, fmt)


def test_exports_are_deterministic_and_identical_after_reopening(
    session: ProjectSession, write_source: WriteSource, project_path: Path, tmp_path: Path
) -> None:
    build(session, write_source)
    first = {fmt: export(session, tmp_path, fmt, "a") for fmt in ExportFormat}
    assert {fmt: export(session, tmp_path, fmt, "b") for fmt in ExportFormat} == first
    session.close()
    result = ProjectSession.open(project_path)
    assert isinstance(result, SessionOpened)
    with result.session as again:
        assert {fmt: export(again, tmp_path, fmt, "c") for fmt in ExportFormat} == first


def test_edits_and_moves_show_in_the_next_export_and_codings_keep_their_ids(
    session: ProjectSession, write_source: WriteSource, project_path: Path, tmp_path: Path
) -> None:
    c = build(session, write_source)
    codings = rows(project_path, "SELECT * FROM coding ORDER BY id")
    tema = next(n for n in code_hierarchy(session) if n.code_id == c["tema"])
    edit_code(session, c["tema"], expected=tema, name="Tema nuevo", description="d", color=None)
    tema = next(n for n in code_hierarchy(session) if n.code_id == c["tema"])
    move_code(session, c["tema"], expected=tema, parent_id=None)
    parsed = {r["codigo_id"]: r for r in csv_rows(export(session, tmp_path, ExportFormat.CSV))}
    assert parsed[c["tema"]]["codigo_nombre"] == "Tema nuevo" and parsed[c["tema"]]["codigo_superior_id"] == ""
    assert parsed[c["tema"]]["nivel"] == "1" and parsed[c["sub"]]["nivel"] == "2"  # its subcode moved with it
    assert parsed[c["tema"]]["codificaciones_directas"] == "2"
    assert rows(project_path, "SELECT * FROM coding ORDER BY id") == codings


def test_an_empty_codebook_writes_nothing(session: ProjectSession, tmp_path: Path) -> None:
    out = tmp_path / "salida"
    out.mkdir()
    for fmt in ExportFormat:
        assert export_codebook(session, out / f"vacio.{fmt.value}", fmt) == EmptyCodebook(fmt)
    assert list(out.iterdir()) == []


def test_a_single_root_code(session: ProjectSession, tmp_path: Path) -> None:
    code = create_code(session, "\u00danico")
    (row,) = csv_rows(export(session, tmp_path, ExportFormat.CSV))
    assert (row["codigo_id"], row["codigo_superior_id"], row["numero"], row["nivel"]) == (code, "", "1", "1")
    assert row["codificaciones_directas"] == "0" and row["descripcion"] == ""


# --- consistency and integrity ---------------------------------------------------------------------------------------


def test_the_codebook_is_read_in_one_transaction_no_write_can_interleave(
    session: ProjectSession, write_source: WriteSource, project_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = build(session, write_source)
    outsider = sqlite3.connect(project_path, timeout=0, isolation_level=None)
    attempts: list[str] = []
    real_counts = repo.coding_counts

    def interleaving_write(read: Any) -> Any:
        outsider.execute("BEGIN IMMEDIATE")
        outsider.execute("UPDATE code SET name = 'Cambiado' WHERE id = ?", (c["tema"],))
        try:
            outsider.execute("COMMIT")
            attempts.append("committed")
        except sqlite3.OperationalError:
            outsider.execute("ROLLBACK")
            attempts.append("blocked")
        return real_counts(read)

    monkeypatch.setattr(repo, "coding_counts", interleaving_write)
    try:
        snapshot = codebook_export(session)
    finally:
        monkeypatch.undo()
        outsider.close()
    assert attempts == ["blocked"]  # the shared lock of the read transaction is held to the end
    assert "Cambiado" not in {code.name for code in snapshot.codes}


def test_a_damaged_hierarchy_is_refused_not_repaired(
    session: ProjectSession, write_source: WriteSource, project_path: Path, tmp_path: Path
) -> None:
    c = build(session, write_source)
    raw = sqlite3.connect(project_path, isolation_level=None)
    try:  # a damaged copy: two codes that are each other's ancestor (no root path reaches them)
        raw.execute("UPDATE code SET parent_id = ? WHERE id = ?", (c["sub"], c["cat"]))
    finally:
        raw.close()
    for fmt in ExportFormat:
        with pytest.raises(IntegrityError) as caught:
            export_codebook(session, tmp_path / f"x.{fmt.value}", fmt)
        assert caught.value.code is ErrorCode.INVALID_STORED_RECORD
        assert caught.value.detail["reason"] == "code_hierarchy"
    assert list(tmp_path.glob("x.*")) == []


# --- publication -----------------------------------------------------------------------------------------------------


def test_an_existing_destination_is_refused_and_left_untouched(
    session: ProjectSession, write_source: WriteSource, tmp_path: Path
) -> None:
    build(session, write_source)
    target = tmp_path / "libro.md"
    target.write_bytes(b"anterior")
    with pytest.raises(StorageError) as caught:
        export_codebook(session, target, ExportFormat.MARKDOWN)
    assert caught.value.code is ErrorCode.ALREADY_EXISTS and target.read_bytes() == b"anterior"


def test_a_write_failure_leaves_no_target_and_no_partial_file(
    session: ProjectSession, write_source: WriteSource, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build(session, write_source)
    out = tmp_path / "salida"
    out.mkdir()
    real_write = os.write

    def failing_write(fd: int, data: Any) -> int:
        real_write(fd, bytes(data)[:10])
        raise OSError(errno.ENOSPC, "full")

    monkeypatch.setattr("aspicioqda.storage.export_file.os.write", failing_write)
    with pytest.raises(StorageError) as caught:
        export_codebook(session, out / "libro.txt", ExportFormat.TEXT)
    assert caught.value.code is ErrorCode.DISK_FULL and list(out.iterdir()) == []
    assert "libro" not in str(caught.value) and str(out) not in str(caught.value)


def test_the_project_and_its_backups_are_only_read(
    session: ProjectSession, write_source: WriteSource, project_path: Path, tmp_path: Path
) -> None:
    build(session, write_source)
    folder = project_path.parent
    before = {p: p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file() and p.suffix != ".lock"}
    assert any(".backups" in str(p) for p in before)
    for fmt in ExportFormat:
        export(session, tmp_path, fmt)
    after = {p: p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file() and p.suffix != ".lock"}
    assert after == before


@pytest.mark.parametrize("where", ["wrong_suffix", "backups", "missing_folder"])
def test_unusable_destinations_are_refused(
    session: ProjectSession, write_source: WriteSource, project_path: Path, tmp_path: Path, where: str
) -> None:
    build(session, write_source)
    target = {
        "wrong_suffix": tmp_path / "libro.txt",
        "backups": project_path.parent / f"{project_path.name}.backups" / "libro.csv",
        "missing_folder": tmp_path / "no-existe" / "libro.csv",
    }[where]
    with pytest.raises(AppError) as caught:
        export_codebook(session, target, ExportFormat.CSV)
    expected = ErrorCode.NOT_FOUND if where == "missing_folder" else ErrorCode.INVALID_FILE_NAME
    assert caught.value.code is expected and not target.exists()
