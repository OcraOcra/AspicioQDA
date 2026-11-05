"""Stage 5.5: the read-only coded-quotation export (snapshot, Markdown, CSV, plain text, safe publication).

Synthetic projects and texts only, under pytest's tmp_path. The parsers below follow the documented format rules
(``interchange.coded_quotations`` module docstring), so they also check that those rules are sufficient to recover
the exact stored text.
"""

import csv
import errno
import hashlib
import io
import os
import re
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.app.commands import apply_code, create_code, create_quotation, import_text_document
from aspicioqda.app.exports import CodingExport, ExportCoding, ExportDocument, ExportQuotation, coding_export
from aspicioqda.app.queries import list_documents, quotations_by_document
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.errors import AppError, ErrorCode, StorageError, ValidationError
from aspicioqda.domain.ids import AuthorId, CodeId, CodingId, DocumentId, ProjectId, QuotationId, RevisionId
from aspicioqda.domain.offsets import CodePoint
from aspicioqda.interchange.coded_quotations import (
    CSV_COLUMNS,
    FORMULA_GUARD,
    ExportFormat,
    ExportSummary,
    NothingToExport,
    export_coded_quotations,
    render_markdown,
    render_text,
)
from aspicioqda.storage import export_file, fsops, repo

type Source = Callable[[str, bytes], Path]

TEXT_A = (
    'Uno \U0001f600 dos, "tres"; cuatro\n'  # emoji, comma, quotes, semicolon
    "caf\u00e9 y cafe\u0301 con ZWJ \U0001f469\u200d\U0001f4bb\n"  # precomposed vs combining; a ZWJ sequence
    "# t\u00edtulo *\u00e9nfasis* [enlace](x) <b>html</b> ```c\u00f3digo``` | tabla |\n"  # Markdown-special characters
    "----- FIN DEL CONTENIDO -----\n"  # resembles the text format's delimiter
    "\tfin con tabulaci\u00f3n y espacio \n"
)
TEXT_B = "=SUMA(A1:A9)\n+1 -2 @usuario\nnormal\n"


def _span(text: str, start: str, end: str) -> tuple[int, int]:
    """Code-point offsets from ``start``'s first character to ``end``'s last (synthetic fixtures only)."""
    first = text.index(start)
    return first, text.index(end, first) + len(end)


def build(session: ProjectSession, write_source: Source) -> dict[str, Any]:
    """Two documents; one quotation with one code, one multi-line quotation with two codes, a formula-like
    quotation, and one uncoded quotation."""
    doc_a = import_text_document(session, write_source("entrevista_a.txt", TEXT_A.encode())).document_id
    doc_b = import_text_document(session, write_source("entrevista_b.txt", TEXT_B.encode())).document_id
    tema = create_code(session, "Tema")
    riesgo = create_code(session, "-Riesgo")
    comillas = create_code(session, 'C\u00f3digo "x", y')
    q1 = create_quotation(session, doc_a, *_span(TEXT_A, "\U0001f600", '"tres"')).quotation_id
    q2_span = _span(TEXT_A, "cafe\u0301", "-----\n")  # multi-line, starts with a combining sequence
    q2 = create_quotation(session, doc_a, *q2_span, comment="comentario\ncon dos l\u00edneas").quotation_id
    q3 = create_quotation(session, doc_b, 0, len(TEXT_B) - 1).quotation_id  # starts with "="
    create_quotation(session, doc_b, len("=SUMA(A1:A9)\n"), len("=SUMA(A1:A9)\n+1"))  # uncoded
    apply_code(session, q1, tema)
    apply_code(session, q2, tema)
    apply_code(session, q2, riesgo)
    apply_code(session, q3, comillas)
    return {"doc_a": doc_a, "doc_b": doc_b, "q1": q1, "q2": q2, "q3": q3, "tema": tema, "riesgo": riesgo}


def export(session: ProjectSession, folder: Path, fmt: ExportFormat, name: str = "resultados") -> bytes:
    target = folder / f"{name}.{fmt.value}"
    outcome = export_coded_quotations(session, target, fmt)
    assert isinstance(outcome, ExportSummary)
    data = target.read_bytes()
    assert outcome.size == len(data) and outcome.sha256 == hashlib.sha256(data).hexdigest()
    return data


def csv_rows(data: bytes) -> list[dict[str, str]]:
    """Rows with the formula guard removed exactly where ``celdas_protegidas`` says it was added."""
    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8"), newline="")))
    for row in rows:
        for column in filter(None, row["celdas_protegidas"].split(";")):
            assert row[column].startswith(FORMULA_GUARD)
            row[column] = row[column][len(FORMULA_GUARD) :]
    return rows


def markdown_snapshots(text: str) -> list[str]:
    lines, found = text.split("\n"), []
    for i, line in enumerate(lines):
        if line.startswith("Texto de la cita ") and line.endswith(":"):
            fence_line = lines[i + 2]
            fence = fence_line[: len(fence_line) - len("text")]
            assert set(fence) == {"`"} and fence_line.endswith("text")
            end = lines.index(fence, i + 3)
            found.append("\n".join(lines[i + 3 : end]))
    return found


def text_snapshots(text: str) -> list[str]:
    lines = text.split("\n")
    start = lines[lines.index("C\u00d3MO LEER ESTE ARCHIVO") + 4].strip()
    end = lines[lines.index("C\u00d3MO LEER ESTE ARCHIVO") + 5].strip()
    found = []
    for i, line in enumerate(lines):
        if line.startswith("  Texto de la cita ") and line.endswith(":"):
            assert lines[i + 1] == start
            close = lines.index(end, i + 2)
            found.append("\n".join(lines[i + 2 : close]))
    return found


def expected_snapshots() -> list[str]:
    a1, a2 = _span(TEXT_A, "\U0001f600", '"tres"'), _span(TEXT_A, "cafe\u0301", "-----\n")
    return [TEXT_A[a1[0] : a1[1]], TEXT_A[a2[0] : a2[1]], TEXT_B[: len(TEXT_B) - 1]]


def folder_digests(folder: Path) -> dict[str, str]:
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*"))
        if p.is_file() and p.suffix != ".lock"
    }


# --- records ---------------------------------------------------------------------------------------------------------


def test_each_coding_is_one_csv_record_with_exact_ids_offsets_and_snapshots(
    session: ProjectSession, write_source: Source, tmp_path: Path
) -> None:
    ids = build(session, write_source)
    data = export(session, tmp_path, ExportFormat.CSV)
    rows = csv_rows(data)
    assert [(r["cita_id"], r["codigo_nombre"]) for r in rows] == [
        (ids["q1"], "Tema"),
        (ids["q2"], "-Riesgo"),  # a quotation with two codes: two records, by code name
        (ids["q2"], "Tema"),
        (ids["q3"], 'C\u00f3digo "x", y'),
    ]
    assert len({r["codificacion_id"] for r in rows}) == 4
    stored = {
        q.quotation_id: q for d in list_documents(session) for q in quotations_by_document(session, d.document_id)
    }
    texts = {ids["doc_a"]: TEXT_A, ids["doc_b"]: TEXT_B}
    for row in rows:
        q = stored[QuotationId(row["cita_id"])]
        start, end = int(row["inicio_cp"]), int(row["fin_cp"])
        assert (start, end, int(row["longitud_cp"])) == (q.start, q.end, q.end - q.start)
        assert row["cita_texto"] == q.text_snapshot == texts[DocumentId(row["documento_id"])][start:end]
        assert row["revision_id"] == q.revision_id and row["revision_texto_sha256"] == q.revision_text_sha256
        assert row["cita_autoria_id"] == q.created_by and row["cita_autoria_nombre"] == "Investigadora Secreta Rojas"
    assert {r["documento_nombre"] for r in rows} == {"entrevista_a", "entrevista_b"}
    assert rows[1]["cita_comentario"] == "comentario\ncon dos l\u00edneas"


def test_markdown_and_text_reproduce_every_snapshot_exactly(
    session: ProjectSession, write_source: Source, tmp_path: Path
) -> None:
    ids = build(session, write_source)
    markdown = export(session, tmp_path, ExportFormat.MARKDOWN).decode("utf-8")
    plain = export(session, tmp_path, ExportFormat.TEXT).decode("utf-8")
    assert markdown_snapshots(markdown) == expected_snapshots() == text_snapshots(plain)
    for report in (markdown, plain):
        assert report.count(ids["q2"]) == 1  # one quotation entry listing its two codes
        assert "(2):" in report and ids["riesgo"] in report and ids["tema"] in report
        assert "Citas sin codificar (no exportadas): 1" in report
        assert "texto literal de la investigaci\u00f3n" in report
        assert "\r" not in report and not report.startswith("\ufeff")


def test_csv_is_rfc_4180_utf8_with_crlf_records_and_an_explicit_formula_guard(
    session: ProjectSession, write_source: Source, tmp_path: Path
) -> None:
    build(session, write_source)
    data = export(session, tmp_path, ExportFormat.CSV)
    assert not data.startswith(b"\xef\xbb\xbf") and data.endswith(b"\r\n")
    header, _, _ = data.partition(b"\r\n")
    assert header.decode() == ",".join(f'"{c}"' for c in CSV_COLUMNS)
    raw = list(csv.reader(io.StringIO(data.decode("utf-8"), newline="")))
    assert all(len(r) == len(CSV_COLUMNS) for r in raw) and len(raw) == 5
    text_col, code_col, flags = (CSV_COLUMNS.index(c) for c in ("cita_texto", "codigo_nombre", "celdas_protegidas"))
    assert raw[2][code_col] == "'-Riesgo" and raw[2][flags] == "codigo_nombre"
    assert raw[4][text_col] == "'" + TEXT_B[: len(TEXT_B) - 1] and raw[4][flags] == "cita_texto"
    assert raw[1][flags] == "" and raw[1][text_col].startswith("\U0001f600")
    assert b'""tres""' in data and b'"C\xc3\xb3digo ""x"", y"' in data  # quotes doubled inside quoted fields
    assert b"\n" in data.replace(b"\r\n", b"")  # line breaks inside quotations stay LF


def test_ordering_is_deterministic_and_reopening_gives_identical_bytes(
    project_path: Path, session: ProjectSession, write_source: Source, tmp_path: Path
) -> None:
    build(session, write_source)
    before = {f: export(session, tmp_path, f, "antes") for f in ExportFormat}
    again = {f: export(session, tmp_path, f, "otra_vez") for f in ExportFormat}
    assert before == again
    session.close()
    reopened = ProjectSession.open(project_path)
    assert isinstance(reopened, SessionOpened)
    try:
        after = {f: export(reopened.session, tmp_path, f, "despues") for f in ExportFormat}
    finally:
        reopened.session.close()
    assert after == before


def test_nothing_to_export_writes_nothing(session: ProjectSession, write_source: Source, tmp_path: Path) -> None:
    doc = import_text_document(session, write_source("a.txt", b"texto sin codificar")).document_id
    create_quotation(session, doc, 0, 5)
    target = tmp_path / "vacio.md"
    outcome = export_coded_quotations(session, target, ExportFormat.MARKDOWN)
    assert outcome == NothingToExport(ExportFormat.MARKDOWN, 1, 1) and not target.exists()


# --- snapshot consistency --------------------------------------------------------------------------------------------


def test_the_snapshot_is_one_read_transaction_that_no_write_can_interleave(
    project_path: Path,
    session: ProjectSession,
    write_source: Source,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ids = build(session, write_source)
    outsider = sqlite3.connect(project_path, timeout=0, isolation_level=None)
    attempts: list[str] = []
    real_list_quotations = repo.list_quotations

    def interleaving_write(read: Any, document_id: DocumentId) -> Any:
        if not attempts:  # midway through the snapshot, another connection tries to rename a code
            outsider.execute("BEGIN IMMEDIATE")
            outsider.execute("UPDATE code SET name = 'Cambiado' WHERE id = ?", (ids["tema"],))
            try:
                outsider.execute("COMMIT")
                attempts.append("committed")
            except sqlite3.OperationalError:
                outsider.execute("ROLLBACK")
                attempts.append("blocked")
        return real_list_quotations(read, document_id)

    monkeypatch.setattr(repo, "list_quotations", interleaving_write)
    try:
        snapshot = coding_export(session)
    finally:
        monkeypatch.undo()
    assert attempts == ["blocked"]  # the read transaction's shared lock is held for the whole snapshot
    names = {c.code_name for d in snapshot.documents for q in d.quotations for c in q.codings}
    assert "Cambiado" not in names and "Tema" in names
    outsider.execute("UPDATE code SET name = 'Cambiado' WHERE id = ?", (ids["tema"],))  # free once it ended
    outsider.close()
    names = {c.code_name for d in coding_export(session).documents for q in d.quotations for c in q.codings}
    assert "Cambiado" in names and "Tema" not in names


def test_a_snapshot_that_differs_from_the_revision_text_is_refused(
    project_path: Path, session: ProjectSession, write_source: Source, tmp_path: Path
) -> None:
    ids = build(session, write_source)
    raw = sqlite3.connect(project_path, isolation_level=None)
    try:  # a damaged copy: same length, different text (the stored record itself stays well-formed)
        snapshot = raw.execute("SELECT text_snapshot FROM quotation WHERE id = ?", (ids["q1"],)).fetchone()[0]
        raw.execute("UPDATE quotation SET text_snapshot = ? WHERE id = ?", ("X" * len(snapshot), ids["q1"]))
    finally:
        raw.close()
    with pytest.raises(AppError) as caught:
        export_coded_quotations(session, tmp_path / "x.md", ExportFormat.MARKDOWN)
    assert caught.value.code == ErrorCode.SNAPSHOT_MISMATCH and not (tmp_path / "x.md").exists()


# --- publication -----------------------------------------------------------------------------------------------------


def test_an_existing_destination_is_refused_and_left_untouched(
    session: ProjectSession, write_source: Source, tmp_path: Path
) -> None:
    build(session, write_source)
    target = tmp_path / "resultados.csv"
    target.write_bytes(b"anterior")
    with pytest.raises(StorageError) as caught:
        export_coded_quotations(session, target, ExportFormat.CSV)
    assert caught.value.code == ErrorCode.ALREADY_EXISTS and target.read_bytes() == b"anterior"
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_file()) == ["resultados.csv"]


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (OSError(errno.ENOSPC, "full"), ErrorCode.DISK_FULL),
        (PermissionError(errno.EACCES, "denied"), ErrorCode.ACCESS_DENIED),
        (OSError(errno.EIO, "io"), ErrorCode.IO_FAILURE),
    ],
    ids=["disk_full", "permission", "io"],
)
def test_a_write_failure_publishes_nothing_and_removes_only_its_partial_file(
    session: ProjectSession,
    write_source: Source,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: OSError,
    code: ErrorCode,
) -> None:
    build(session, write_source)
    out = tmp_path / "salida"
    out.mkdir()
    (out / "otro.txt").write_bytes(b"ajeno")
    real_write = os.write
    calls: list[int] = []

    def failing_write(fd: int, data: Any) -> int:
        calls.append(fd)
        if len(calls) == 1:
            real_write(fd, bytes(data)[:10])  # something was written before the failure
            raise failure
        return real_write(fd, data)

    monkeypatch.setattr("aspicioqda.storage.export_file.os.write", failing_write)
    with pytest.raises(StorageError) as caught:
        export_coded_quotations(session, out / "resultados.md", ExportFormat.MARKDOWN)
    assert caught.value.code == code
    assert sorted(p.name for p in out.iterdir()) == ["otro.txt"]  # no target, no partial file left
    assert str(out) not in str(caught.value) and "resultados" not in str(caught.value)


def test_a_failed_publication_never_replaces_a_file_that_appeared_meanwhile(
    session: ProjectSession, write_source: Source, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build(session, write_source)
    target = tmp_path / "resultados.txt"
    real_rename = fsops.rename_no_replace

    def someone_else_first(source: Path, destination: Path) -> None:
        destination.write_bytes(b"de otro programa")
        real_rename(source, destination)

    monkeypatch.setattr("aspicioqda.storage.export_file.rename_no_replace", someone_else_first)
    with pytest.raises(StorageError) as caught:
        export_coded_quotations(session, target, ExportFormat.TEXT)
    assert caught.value.code == ErrorCode.ALREADY_EXISTS and target.read_bytes() == b"de otro programa"
    assert [p.name for p in tmp_path.iterdir() if p.name.endswith(export_file.PARTIAL_SUFFIX)] == []


def test_cleanup_never_removes_a_file_it_did_not_create(
    session: ProjectSession, write_source: Source, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build(session, write_source)
    out = tmp_path / "salida"
    out.mkdir()

    def replaced_then_failing(source: Path, destination: Path) -> None:
        os.rename(source, out / "movido.bin")  # the closed partial file is swapped for another file at its name
        source.write_bytes(b"no es de la exportacion")
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "rename_failed"})

    monkeypatch.setattr("aspicioqda.storage.export_file.rename_no_replace", replaced_then_failing)
    with pytest.raises(StorageError):
        export_coded_quotations(session, out / "resultados.md", ExportFormat.MARKDOWN)
    leftovers = sorted(p.name for p in out.iterdir())
    assert len(leftovers) == 2 and "movido.bin" in leftovers and "resultados.md" not in leftovers


def test_export_never_changes_the_project_or_its_backups(
    project_path: Path, session: ProjectSession, write_source: Source, tmp_path: Path
) -> None:
    build(session, write_source)
    folder = project_path.parent
    before = folder_digests(folder)
    assert any(name.startswith("estudio.aspicio.backups/") for name in before)
    for fmt in ExportFormat:
        export(session, tmp_path, fmt)
    assert folder_digests(folder) == before


@pytest.mark.parametrize(
    ("where", "code"),
    [
        ("backups", ErrorCode.INVALID_FILE_NAME),
        ("wrong_suffix", ErrorCode.INVALID_FILE_NAME),
        ("missing_folder", ErrorCode.NOT_FOUND),
        ("relative", ErrorCode.INVALID_FILE_NAME),
    ],
)
def test_unusable_destinations_are_refused_without_writing(
    project_path: Path, session: ProjectSession, write_source: Source, tmp_path: Path, where: str, code: ErrorCode
) -> None:
    build(session, write_source)
    targets = {
        "backups": Path(f"{project_path}.backups") / "resultados.md",
        "wrong_suffix": tmp_path / "resultados.csv",
        "missing_folder": tmp_path / "no-existe" / "resultados.md",
        "relative": Path("resultados.md"),
    }
    before = folder_digests(project_path.parent)
    with pytest.raises((StorageError, ValidationError)) as caught:
        export_coded_quotations(session, targets[where], ExportFormat.MARKDOWN)
    assert caught.value.code == code and not targets[where].exists()
    assert folder_digests(project_path.parent) == before


# --- renderers on synthetic snapshots --------------------------------------------------------------------------------

_HASH = "0" * 64


def _snapshot(
    snapshot: str, *, code_name: str = "Tema", project_name: str = "Proyecto", comment: str = ""
) -> CodingExport:
    author = AuthorId("00000000-0000-4000-8000-000000000001")
    coding = ExportCoding(
        CodingId("00000000-0000-4000-8000-000000000002"),
        CodeId("00000000-0000-4000-8000-000000000003"),
        code_name,
        "2026-01-01T00:00:00.000Z",
        author,
        "Autora",
    )
    quotation = ExportQuotation(
        QuotationId("00000000-0000-4000-8000-000000000004"),
        RevisionId("00000000-0000-4000-8000-000000000005"),
        1,
        _HASH,
        CodePoint(0),
        CodePoint(len(snapshot)),
        snapshot,
        comment,
        "2026-01-01T00:00:00.000Z",
        author,
        "Autora",
        (coding, replace(coding, coding_id=CodingId("00000000-0000-4000-8000-000000000006"))),  # repeated code
    )
    document = ExportDocument(DocumentId("00000000-0000-4000-8000-000000000007"), "Doc", (quotation,))
    return CodingExport(ProjectId("00000000-0000-4000-8000-000000000008"), project_name, "", 1, 1, (document,))


@pytest.mark.parametrize(
    "snapshot",
    [
        "````\ncuatro acentos graves\n`````",
        "```text\ncerrar```\n```",
        "l\u00ednea\n\nfinal con salto\n",
        "\U0001f469\u200d\U0001f4bb e\u0301 \u2028 \u2029 \t\x0b",
        "> cita\n- lista\n1. uno\n<div>&amp;</div>",
    ],
    ids=["backtick_runs", "fence_lookalike", "trailing_newline", "unicode_separators", "markdown_blocks"],
)
def test_markdown_fences_keep_any_quotation_literal(snapshot: str) -> None:
    rendered = render_markdown(_snapshot(snapshot)).text
    assert markdown_snapshots(rendered) == [snapshot]
    longest = max((len(run) for run in re.findall("`+", snapshot)), default=0)
    lines = rendered.split(chr(10))
    fence = lines[lines.index("Texto de la cita 1.1:") + 2].removesuffix("text")
    assert len(fence) == max(3, longest + 1)


def test_markdown_escapes_inline_names_and_fences_multiline_ones() -> None:
    rendered = render_markdown(
        _snapshot("x", code_name="*x* [y](z) <b>&amp;</b> `c` |t| ~s~ $m$", project_name="dos\nl\u00edneas")
    ).text
    assert "\\*x\\* \\[y\\](z) \\<b\\>\\&amp;\\</b\\> \\`c\\` \\|t\\| \\~s\\~ \\$m\\$" in rendered
    assert "Nombre del proyecto:\n\n```text\ndos\nl\u00edneas\n```" in rendered
    assert "- Nombre: v\u00e9ase el bloque \u00abNombre del proyecto\u00bb a continuaci\u00f3n" in rendered
    assert rendered.count("codificaci\u00f3n `00000000-0000-4000-8000-00000000000") == 2  # the repeated code twice


def test_text_delimiters_never_collide_with_exported_content() -> None:
    tricky = "----- FIN DEL CONTENIDO -----\n----- INICIO DEL CONTENIDO #1 -----\nfin"
    rendered = render_text(_snapshot(tricky, comment="----- FIN DEL CONTENIDO #2 -----")).text
    assert "    ----- INICIO DEL CONTENIDO #3 -----" in rendered
    assert text_snapshots(rendered) == [tricky]
    assert rendered.count("Nombre del c\u00f3digo: Tema") == 2  # the repeated code is listed for each coding
    assert "\n----- INICIO DEL CONTENIDO #3 -----\n----- FIN DEL CONTENIDO #2 -----\n----- FIN DEL CONTENIDO #3" in (
        rendered
    )


def test_plain_text_keeps_unicode_and_line_breaks_exactly() -> None:
    snapshot = "e\u0301\U0001f600\n\nsegunda l\u00ednea\u2028 sep\r"
    rendered = render_text(_snapshot(snapshot, project_name="  con espacios")).text
    assert text_snapshots(rendered) == [snapshot]
    assert (
        "  Nombre (contenido delimitado a continuaci\u00f3n):\n----- INICIO DEL CONTENIDO -----\n  con espacios\n"
        in (rendered)
    )
