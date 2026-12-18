"""Stage A9.4: export of the retrieval shown in "Citas codificadas" (snapshot, Markdown, CSV, plain text).

Synthetic data only, under pytest's ``tmp_path``. The expectations come from an **independent SQL oracle**: a plain
read-only ``sqlite3`` connection with a recursive CTE for the selected code and its descendants (with their depth),
``IN`` / ``EXISTS`` / ``NOT EXISTS`` for the filter, and an ordinary ``ORDER BY``. It calls none of the production
retrieval or filter functions; the world is built through the application commands, every expectation is read back
with SQL. The exported files are read back with parsers that follow the documented formats
(``interchange.retrieval_export``), so they also check that those rules are enough to recover the exact stored text.
"""

import csv
import hashlib
import io
import json
import random
import re
import sqlite3
from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.app.attributes import create_attribute, set_document_attributes
from aspicioqda.app.commands import (
    apply_code,
    create_code,
    create_quotation,
    edit_code,
    import_text_document,
    move_code,
    remove_coding,
)
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.queries import code_hierarchy
from aspicioqda.app.retrieval import (
    CodeRetrieval,
    FilteredRetrieval,
    MatchKind,
    retrieve_by_code,
    retrieve_filtered,
)
from aspicioqda.app.retrieval_export import RetrievedExportCoding, ShownRetrieval, retrieval_export, shown_retrieval
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.errors import AppError, ErrorCode, IntegrityError, StorageError, ValidationError
from aspicioqda.domain.ids import AttributeId, CodeId, CodingId, DocumentGroupId, DocumentId, QuotationId
from aspicioqda.domain.offsets import CodePoint
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER, RetrievalFilter
from aspicioqda.interchange import coded_quotations as cq
from aspicioqda.interchange.coded_quotations import TEXT_EXPORT_FORMATS, ExportFormat, export_coded_quotations
from aspicioqda.interchange.retrieval_export import (
    RETRIEVAL_CSV_COLUMNS,
    NothingRetrieved,
    RetrievalExportSummary,
    export_retrieval,
    render_retrieval_csv,
    render_retrieval_markdown,
    render_retrieval_text,
)

type WriteSource = Callable[[str, bytes], Path]

NBSP = chr(0xA0)
LS = chr(0x2028)
PS = chr(0x2029)
ACUTE = chr(0x301)
ASTRAL = chr(0x1F600)
ZWJ_SEQUENCE = chr(0x1F469) + chr(0x200D) + chr(0x1F4BB)
E_ACUTE = chr(0xE9)
FENCE = "`" * 3

#: The fixture texts. TEXT_A carries every character the export must keep exactly; TEXT_B is plain; TEXT_C starts with
#: formula characters and imitates the plain-text delimiter.
TEXT_A = (
    f"Uno{NBSP}dos{LS}tres{PS}cuatro\n"
    f"cafe{ACUTE} y caf{E_ACUTE} con {ASTRAL} y {ZWJ_SEQUENCE}\n"
    f'comillas "dobles", coma; {FENCE}c{chr(0xF3)}digo{FENCE} # t{chr(0xED)}tulo *x* [y](z) <b> | t |\n'
    "----- FIN DEL CONTENIDO -----\n"
    "cierre con espacio \n"
)
TEXT_B = "alfa beta gamma delta epsilon\nzeta eta theta iota kappa\n"
TEXT_C = "=SUMA(A1:A9) y mas\n+1 -2 @usuario\nlambda mu nu\n"


def span(text: str, first: str, last: str | None = None) -> tuple[int, int]:
    start = text.index(first)
    stop = text.index(last or first, start) + len(last or first)
    return start, stop


@dataclass
class World:
    session: ProjectSession
    path: Path
    docs: dict[str, DocumentId]
    groups: dict[str, DocumentGroupId]
    sector: AttributeId
    codes: dict[str, CodeId]
    q: dict[str, QuotationId]
    codings: dict[tuple[str, str], CodingId]


def build_world(session: ProjectSession, project_path: Path, write_source: WriteSource) -> World:
    """Three documents (A: Unicode; B: plain; C: formula-like), group Norte = A and B, attribute Sector (A Salud, B
    Educacion, C without a value), codes Raiz > Hijo > Nieto, Otro and a category Cat > Sub.

    Quotations and their codings (R = Raiz, H = Hijo, N = Nieto, O = Otro, S = Sub):
    qa1 (A, Unicode) R+H+O; qa2 (A) N; qa3 (A) O; qb1 (B) H; qb2 (B) R; qc1 (C, formula) H+N."""
    docs: dict[str, DocumentId] = {}
    for name, text in (("A", TEXT_A), ("B", TEXT_B), ("C", TEXT_C)):
        docs[name] = import_text_document(session, write_source(f"{name}.txt", text.encode()), name=name).document_id
    group = create_document_group(session, "Norte")
    set_group_members(session, group, expected_members=(), members=[docs["A"], docs["B"]])
    sector = create_attribute(session, "Sector", AttributeType.TEXT)
    set_document_attributes(session, docs["A"], expected_values={}, changes={sector: "Salud"})
    set_document_attributes(session, docs["B"], expected_values={}, changes={sector: "Educaci" + chr(0xF3) + "n"})
    codes: dict[str, CodeId] = {}
    codes["R"] = create_code(session, "Raiz")
    codes["H"] = create_code(session, "Hijo", parent_id=codes["R"])
    codes["N"] = create_code(session, "Nieto", parent_id=codes["H"])
    codes["O"] = create_code(session, "Otro")
    codes["Cat"] = create_code(session, "Categoria", is_codable=False)
    codes["S"] = create_code(session, "Sub", parent_id=codes["Cat"])
    spans = {
        "qa1": ("A", *span(TEXT_A, f"Uno{NBSP}dos{LS}tres{PS}cuatro")),
        "qa2": ("A", *span(TEXT_A, "cafe", ZWJ_SEQUENCE)),
        "qa3": ("A", *span(TEXT_A, "comillas", "| t |")),
        "qb1": ("B", *span(TEXT_B, "alfa", "gamma")),
        "qb2": ("B", *span(TEXT_B, "zeta", "iota")),
        "qc1": ("C", *span(TEXT_C, "=SUMA", "+1 -2")),
    }
    q = {key: create_quotation(session, docs[d], s, e).quotation_id for key, (d, s, e) in spans.items()}
    plan = {
        "qa1": "RHO",
        "qa2": "N",
        "qa3": "O",
        "qb1": "H",
        "qb2": "R",
        "qc1": "HN",
    }
    codings: dict[tuple[str, str], CodingId] = {}
    for key, letters in plan.items():
        for letter in letters:
            codings[(key, letter)] = apply_code(session, q[key], codes[letter])
    return World(session, project_path, docs, {"Norte": group}, sector, codes, q, codings)


@pytest.fixture
def world(session: ProjectSession, project_path: Path, write_source: WriteSource) -> World:
    return build_world(session, project_path, write_source)


# --- the independent oracle ----------


def sql(path: Path, query: str, parameters: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return [tuple(row) for row in conn.execute(query, parameters).fetchall()]
    finally:
        conn.close()


def scope_sql(
    documents: set[str], groups: set[str], conditions: dict[str, tuple[set[str], bool]]
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    parameters: list[Any] = []
    if documents:
        clauses.append(f"d.id IN ({','.join('?' * len(documents))})")
        parameters += sorted(documents)
    if groups:
        clauses.append(
            "EXISTS (SELECT 1 FROM document_group_member m WHERE m.document_id = d.id"
            f" AND m.group_id IN ({','.join('?' * len(groups))}))"
        )
        parameters += sorted(groups)
    for attribute_id, (values, missing) in sorted(conditions.items()):
        alternatives: list[str] = []
        if values:
            alternatives.append(
                "EXISTS (SELECT 1 FROM document_attribute_value v WHERE v.document_id = d.id AND v.attribute_id = ?"
                f" AND v.value IN ({','.join('?' * len(values))}))"
            )
            parameters += [attribute_id, *sorted(values)]
        if missing:
            alternatives.append(
                "NOT EXISTS (SELECT 1 FROM document_attribute_value v"
                " WHERE v.document_id = d.id AND v.attribute_id = ?)"
            )
            parameters.append(attribute_id)
        clauses.append("(" + " OR ".join(alternatives) + ")")
    return (" AND ".join(clauses) if clauses else "1"), parameters


@dataclass(frozen=True)
class OracleRow:
    quotation_id: str
    coding_id: str
    code_id: str
    depth: int


def oracle_rows(
    path: Path,
    code_id: str,
    include: bool,
    documents: Collection[str] = (),
    groups: Collection[str] = (),
    conditions: dict[str, tuple[set[str], bool]] | None = None,
) -> list[OracleRow]:
    """Every matching coding relationship, in the documented order, from SQL alone."""
    where, parameters = scope_sql(set(documents), set(groups), conditions or {})
    seed = "SELECT ?1, 0"
    recursive = " UNION ALL SELECT k.id, s.depth + 1 FROM code k JOIN sub s ON k.parent_id = s.id" if include else ""
    rows = sql(
        path,
        f"WITH RECURSIVE sub(id, depth) AS ({seed}{recursive})"
        " SELECT q.id, c.id, c.code_id, s.depth FROM coding c JOIN sub s ON c.code_id = s.id"
        " JOIN quotation q ON q.id = c.quotation_id"
        f" WHERE q.document_id IN (SELECT d.id FROM document d WHERE {where})"
        " ORDER BY (SELECT created_at FROM document d WHERE d.id = q.document_id), q.document_id, q.start_cp, q.end_cp,"
        " q.id, s.depth, (SELECT name FROM code k WHERE k.id = c.code_id), c.code_id, c.id",
        (code_id, *parameters),
    )
    return [OracleRow(str(r[0]), str(r[1]), str(r[2]), int(r[3])) for r in rows]


# --- reading the exports back ----------


def shown_for(
    world: World, code: str, include: bool, criteria: RetrievalFilter = EMPTY_RETRIEVAL_FILTER
) -> ShownRetrieval:
    """What the window would hold after displaying this retrieval (the same call the window makes)."""
    value: CodeRetrieval | FilteredRetrieval
    if criteria.is_empty:
        value = retrieve_by_code(world.session, world.codes[code], include)
    else:
        value = retrieve_filtered(world.session, world.codes[code], include, criteria)
    return shown_retrieval(value, criteria, include)


def export(world: World, tmp_path: Path, shown: ShownRetrieval, fmt: ExportFormat, name: str = "salida") -> Path:
    target = tmp_path / "salidas" / f"{name}.{fmt.value}"
    target.parent.mkdir(exist_ok=True)
    outcome = export_retrieval(world.session, target, fmt, shown)
    assert isinstance(outcome, RetrievalExportSummary), outcome
    return target


def csv_rows(path: Path) -> list[dict[str, str]]:
    text = path.read_bytes().decode("utf-8")
    assert text.endswith("\r\n") and not text.startswith("\ufeff")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    assert tuple(reader.fieldnames or ()) == RETRIEVAL_CSV_COLUMNS
    return list(reader)


def unprotect(row: dict[str, str], column: str) -> str:
    """Remove the one apostrophe the CSV prepends to a protected cell (documented)."""
    value = row[column]
    if column in row["celdas_protegidas"].split(";"):
        assert value.startswith("'")
        return value[1:]
    return value


MD_QUOTATION = re.compile(r"^### Cita (\d+\.\d+)\n\n- Identificador: `([0-9a-f-]{36})`", re.MULTILINE)
MD_CODING = re.compile(r"codificaci\u00f3n `([0-9a-f-]{36})`")
TXT_QUOTATION = re.compile(r"^CITA (\d+\.\d+)\n-{72}\n  Identificador: ([0-9a-f-]{36})$", re.MULTILINE)
TXT_CODING = re.compile(r"; codificaci\u00f3n ([0-9a-f-]{36}),")


def md_text_of(content: str, number: str) -> str:
    """The exact stored text of quotation ``number`` from its fenced block (the block ends with one added LF)."""
    match = re.search(
        rf"^Texto de la cita {re.escape(number)}:\n\n(`{{3,}})text\n(.*?)\n\1$", content, re.MULTILINE | re.DOTALL
    )
    assert match is not None
    return match.group(2)


def txt_text_of(content: str, number: str, start: str, end: str) -> str:
    match = re.search(
        rf"^  Texto de la cita {re.escape(number)}:\n{re.escape(start)}\n(.*?)\n{re.escape(end)}$",
        content,
        re.MULTILINE | re.DOTALL,
    )
    assert match is not None
    return match.group(1)


def read(path: Path) -> str:
    data = path.read_bytes()
    assert not data.startswith(b"\xef\xbb\xbf")
    return data.decode("utf-8")


def assert_matches_oracle(world: World, tmp_path: Path, code: str, include: bool, criteria: RetrievalFilter) -> int:
    """The three exports of one retrieval equal the SQL oracle: same relationships, order, kinds and depths; the same
    distinct quotations as the retrieval; nothing else. Returns the number of relationships."""
    for leftover in (tmp_path / "salidas").glob("*"):  # every call writes its own set of files
        leftover.unlink()
    expected = oracle_rows(
        world.path,
        world.codes[code],
        include,
        set(criteria.document_ids),
        set(criteria.documents.group_ids),
        {c.attribute_id: (set(c.values), c.include_missing) for c in criteria.documents.conditions},
    )
    shown = shown_for(world, code, include, criteria)
    retrieved = [
        r.view.quotation_id
        for r in (retrieve_filtered(world.session, world.codes[code], include, criteria).retrieval.quotations)
    ]
    expected_quotations = list(dict.fromkeys(row.quotation_id for row in expected))
    assert retrieved == expected_quotations  # the retrieval itself equals the oracle
    if not expected:
        assert export_retrieval(world.session, tmp_path / "vacio.csv", ExportFormat.CSV, shown) == NothingRetrieved(
            ExportFormat.CSV, not criteria.is_empty
        )
        assert not (tmp_path / "vacio.csv").exists()
        return 0
    rows = csv_rows(export(world, tmp_path, shown, ExportFormat.CSV))
    assert [(r["cita_id"], r["codificacion_id"], r["codigo_id"], int(r["profundidad_subcodigo"])) for r in rows] == [
        (e.quotation_id, e.coding_id, e.code_id, e.depth) for e in expected
    ]
    for row, e in zip(rows, expected, strict=True):
        assert row["coincidencia"] == ("directa" if e.depth == 0 else "subcodigo")
        assert row["codigo_seleccionado_id"] == world.codes[code]
        assert row["incluye_subcodigos"] == ("si" if include else "no")
        assert row["filtro_activo"] == ("no" if criteria.is_empty else "si")
    assert list(dict.fromkeys(r["cita_id"] for r in rows)) == retrieved
    markdown = read(export(world, tmp_path, shown, ExportFormat.MARKDOWN))
    text = read(export(world, tmp_path, shown, ExportFormat.TEXT))
    assert [m.group(2) for m in MD_QUOTATION.finditer(markdown)] == retrieved  # one section per distinct quotation
    assert [m.group(2) for m in TXT_QUOTATION.finditer(text)] == retrieved
    assert MD_CODING.findall(markdown) == [e.coding_id for e in expected]
    assert TXT_CODING.findall(text) == [e.coding_id for e in expected]
    return len(expected)


# --- membership equals the oracle ----------


@pytest.mark.parametrize("code", ["R", "H", "N", "O", "Cat", "S"])
@pytest.mark.parametrize("include", [False, True])
def test_the_unfiltered_export_equals_the_oracle_for_every_code(
    world: World, tmp_path: Path, code: str, include: bool
) -> None:
    assert_matches_oracle(world, tmp_path, code, include, EMPTY_RETRIEVAL_FILTER)


def test_filtered_exports_equal_the_oracle(world: World, tmp_path: Path) -> None:
    norte = RetrievalFilter.of(documents=DocumentFilter(frozenset({world.groups["Norte"]})))
    only_a = RetrievalFilter.of([world.docs["A"]])
    missing = RetrievalFilter.of(documents=DocumentFilter.of([], [AttributeCondition(world.sector, frozenset(), True)]))
    salud = RetrievalFilter.of(
        documents=DocumentFilter.of([], [AttributeCondition(world.sector, frozenset({"Salud"}), False)])
    )
    nothing = RetrievalFilter.of(
        documents=DocumentFilter.of([], [AttributeCondition(world.sector, frozenset({"Nadie"}), False)])
    )
    total = 0
    for criteria in (norte, only_a, missing, salud, nothing):
        for include in (False, True):
            total += assert_matches_oracle(world, tmp_path, "R", include, criteria)
    assert total > 10


def test_a_seeded_campaign_of_filter_combinations_equals_the_oracle(world: World, tmp_path: Path) -> None:
    rng = random.Random(20_261_123)
    reached: set[tuple[bool, bool, bool]] = set()
    for _round in range(60):
        code = rng.choice(["R", "H", "N", "O", "Cat"])
        include = rng.random() < 0.6
        documents = frozenset(d for d in world.docs.values() if rng.random() < 0.3)
        groups = frozenset(g for g in world.groups.values() if rng.random() < 0.4)
        conditions: list[AttributeCondition] = []
        if rng.random() < 0.5:
            values = frozenset(v for v in ("Salud", "Educaci" + chr(0xF3) + "n", "Otro") if rng.random() < 0.5)
            conditions.append(AttributeCondition(world.sector, values, rng.random() < 0.4 or not values))
        criteria = RetrievalFilter.of(documents, DocumentFilter.of(groups, conditions))
        count = assert_matches_oracle(world, tmp_path, code, include, criteria)
        reached.add((include, not criteria.is_empty, count > 0))
    assert len(reached) >= 6  # subcodes on and off, filtered and not, empty and not


# --- granularity, multi-coding and scope ----------


def test_a_quotation_with_two_matching_codings_has_two_csv_rows_and_one_section(world: World, tmp_path: Path) -> None:
    shown = shown_for(world, "R", True)
    csv_path = export(world, tmp_path, shown, ExportFormat.CSV)
    rows = [r for r in csv_rows(csv_path) if r["cita_id"] == world.q["qa1"]]
    # qa1 carries Raiz (direct), Hijo (a subcode) and Otro (unrelated): only the first two match.
    assert [(r["codigo_nombre"], r["coincidencia"], r["profundidad_subcodigo"]) for r in rows] == [
        ("Raiz", "directa", "0"),
        ("Hijo", "subcodigo", "1"),
    ]
    assert {r["codificacion_id"] for r in rows} == {world.codings[("qa1", "R")], world.codings[("qa1", "H")]}
    assert rows[1]["ruta_codigo"] == "Raiz > Hijo"
    markdown = read(export(world, tmp_path, shown, ExportFormat.MARKDOWN))
    assert markdown.count(f"- Identificador: `{world.q['qa1']}`") == 1
    assert "Codificaciones coincidentes (2):" in markdown
    assert "mediante subc\u00f3digo; nivel 1; ruta: Raiz > Hijo" in markdown


def test_unrelated_codings_and_quotations_are_never_exported(world: World, tmp_path: Path) -> None:
    shown = shown_for(world, "R", False)  # only Raiz itself: qa1 and qb2
    for fmt in TEXT_EXPORT_FORMATS:
        content = read(export(world, tmp_path, shown, fmt, name=f"solo-{fmt.value}"))
        assert world.codings[("qa1", "R")] in content and world.codings[("qb2", "R")] in content
        for unrelated in (("qa1", "H"), ("qa1", "O"), ("qb1", "H"), ("qa2", "N"), ("qc1", "H")):
            assert world.codings[unrelated] not in content
        for quotation in ("qa2", "qa3", "qb1", "qc1"):
            assert world.q[quotation] not in content
    assert "Otro" not in read(tmp_path / "salidas" / "solo-md.md")


def test_a_filtered_out_document_never_appears(world: World, tmp_path: Path) -> None:
    criteria = RetrievalFilter.of([world.docs["B"]])
    shown = shown_for(world, "R", True, criteria)
    for fmt in TEXT_EXPORT_FORMATS:
        content = read(export(world, tmp_path, shown, fmt, name=f"b-{fmt.value}"))
        assert world.q["qb1"] in content and world.q["qb2"] in content
        assert world.q["qa1"] not in content and world.q["qc1"] not in content
        assert world.docs["A"] not in content and world.docs["C"] not in content
    markdown = read(tmp_path / "salidas" / "b-md.md")
    assert "- Filtro: activo" in markdown
    assert f"  - Documento elegido: B (`{world.docs['B']}`)" in markdown


def test_a_category_is_exported_through_its_subcodes_with_a_note(world: World, tmp_path: Path) -> None:
    apply_code(world.session, world.q["qb1"], world.codes["S"])
    shown = shown_for(world, "Cat", True)
    markdown = read(export(world, tmp_path, shown, ExportFormat.MARKDOWN))
    assert "es una categor\u00eda que no se puede aplicar" in markdown
    assert "Categoria > Sub" in markdown
    assert [m.group(2) for m in MD_QUOTATION.finditer(markdown)] == [world.q["qb1"]]


def test_without_a_filter_the_header_says_none_and_with_one_it_gives_the_counts(world: World, tmp_path: Path) -> None:
    plain = read(export(world, tmp_path, shown_for(world, "R", True), ExportFormat.MARKDOWN, name="a"))
    assert "- Filtro: ninguno" in plain and "Documentos en el filtro" not in plain
    norte = RetrievalFilter.of(documents=DocumentFilter(frozenset({world.groups["Norte"]})))
    filtered = read(export(world, tmp_path, shown_for(world, "R", True, norte), ExportFormat.MARKDOWN, name="b"))
    retrieval = retrieve_filtered(world.session, world.codes["R"], True, norte)
    assert f"- Citas de la recuperaci\u00f3n (exportadas): {retrieval.retrieval.total_quotations}" in filtered
    assert f"- Citas del mismo c\u00f3digo sin filtro: {retrieval.unfiltered_total_quotations}" in filtered
    assert f"- Documentos en el filtro: {retrieval.documents_in_scope} de {retrieval.documents_total}" in filtered
    assert "- Grupo elegido: Norte" in filtered
    assert f"- Citas con el c\u00f3digo seleccionado: {retrieval.retrieval.direct_quotations}" in filtered
    assert f"- Codificaciones coincidentes (exportadas): {retrieval.retrieval.matching_codings}" in filtered


def test_the_attribute_filter_is_described_by_name_and_value(world: World, tmp_path: Path) -> None:
    criteria = RetrievalFilter.of(
        documents=DocumentFilter.of([], [AttributeCondition(world.sector, frozenset({"Salud"}), True)])
    )
    markdown = read(export(world, tmp_path, shown_for(world, "R", True, criteria), ExportFormat.MARKDOWN))
    assert (
        f"  - Atributo: Sector (`{world.sector}`), tipo text; valores aceptados: \u00abSalud\u00bb, (sin valor)"
        in markdown
    )
    text = read(export(world, tmp_path, shown_for(world, "R", True, criteria), ExportFormat.TEXT, name="t"))
    assert "    Atributo: Sector" in text and "      Valor aceptado: Salud" in text
    assert "      Se acepta tambi\u00e9n: sin valor" in text


# --- Unicode exactness ----------


def test_the_stored_unicode_text_is_exact_in_all_three_formats(world: World, tmp_path: Path) -> None:
    shown = shown_for(world, "R", True)
    stored = {row[0]: row[1] for row in sql(world.path, "SELECT id, text_snapshot FROM quotation")}
    exact = stored[world.q["qa1"]]
    assert NBSP in exact and LS in exact and PS in exact  # the fixture really holds them
    rows = {r["cita_id"]: r for r in csv_rows(export(world, tmp_path, shown, ExportFormat.CSV))}
    markdown = read(export(world, tmp_path, shown, ExportFormat.MARKDOWN))
    text = read(export(world, tmp_path, shown, ExportFormat.TEXT))
    start = re.search(r"^\s+----- INICIO DEL CONTENIDO( #\d+)? -----$", text, re.MULTILINE)
    assert start is not None
    tag = start.group(1) or ""
    delimiters = (f"----- INICIO DEL CONTENIDO{tag} -----", f"----- FIN DEL CONTENIDO{tag} -----")
    numbers = {m.group(2): m.group(1) for m in MD_QUOTATION.finditer(markdown)}
    numbers_txt = {m.group(2): m.group(1) for m in TXT_QUOTATION.finditer(text)}
    for quotation_id in numbers:
        want = stored[quotation_id]
        assert unprotect(rows[quotation_id], "cita_texto") == want
        assert md_text_of(markdown, numbers[quotation_id]) == want
        assert txt_text_of(text, numbers_txt[quotation_id], *delimiters) == want
    # NFC and NFD stay different, and the text hash of the revision is the stored one.
    qa2 = stored[world.q["qa2"]]
    assert "cafe" + ACUTE in qa2 and unprotect(rows[world.q["qa2"]], "cita_texto").count(ACUTE) == qa2.count(ACUTE)
    assert (
        hashlib.sha256(exact.encode()).hexdigest()
        == hashlib.sha256(unprotect(rows[world.q["qa1"]], "cita_texto").encode()).hexdigest()
    )


def test_formula_like_cells_are_protected_in_the_csv_only(world: World, tmp_path: Path) -> None:
    shown = shown_for(world, "H", True)
    rows = [r for r in csv_rows(export(world, tmp_path, shown, ExportFormat.CSV)) if r["cita_id"] == world.q["qc1"]]
    assert rows and all(r["cita_texto"].startswith("'=SUMA") and "cita_texto" in r["celdas_protegidas"] for r in rows)
    assert unprotect(rows[0], "cita_texto").startswith("=SUMA")
    markdown = read(export(world, tmp_path, shown, ExportFormat.MARKDOWN))
    assert "'=SUMA" not in markdown and "=SUMA(A1:A9)" in markdown  # the other formats never add the apostrophe


def test_the_summary_counts_the_protected_cells(world: World, tmp_path: Path) -> None:
    target = tmp_path / "p.csv"
    outcome = export_retrieval(world.session, target, ExportFormat.CSV, shown_for(world, "H", True))
    assert isinstance(outcome, RetrievalExportSummary)
    assert outcome.protected_cells >= 2 and outcome.codings == len(csv_rows(target))
    assert outcome.sha256 == hashlib.sha256(target.read_bytes()).hexdigest() and outcome.size == target.stat().st_size


def test_names_that_need_blocks_are_kept_exactly(world: World, tmp_path: Path) -> None:
    """A code name with a line break and edge spaces is written in a fenced block and recovered exactly."""
    odd = f" Raro{LS}c{chr(0xF3)}digo "
    code = create_code(world.session, odd, parent_id=world.codes["O"])
    apply_code(world.session, world.q["qb2"], code)
    shown = shown_for(world, "O", True)
    markdown = read(export(world, tmp_path, shown, ExportFormat.MARKDOWN))
    assert f"{FENCE}text\n{odd}\n{FENCE}" in markdown
    rows = csv_rows(export(world, tmp_path, shown, ExportFormat.CSV))
    assert odd in {r["codigo_nombre"] for r in rows}
    assert " > ".join(("Otro", odd)) in {r["ruta_codigo"] for r in rows}


# --- determinism, reopening and the Stage 5.5 export ----------


def test_the_files_are_deterministic_and_equal_after_reopening(
    session: ProjectSession, project_path: Path, write_source: WriteSource, tmp_path: Path
) -> None:
    world = build_world(session, project_path, write_source)
    norte = RetrievalFilter.of(documents=DocumentFilter(frozenset({world.groups["Norte"]})))
    shown = shown_for(world, "R", True, norte)
    first = {fmt: export(world, tmp_path, shown, fmt, name=f"uno-{fmt.value}").read_bytes() for fmt in ExportFormat}
    second = {fmt: export(world, tmp_path, shown, fmt, name=f"dos-{fmt.value}").read_bytes() for fmt in ExportFormat}
    assert first == second
    session.close()
    reopened = ProjectSession.open(project_path)
    assert isinstance(reopened, SessionOpened)
    try:
        again = replace(world, session=reopened.session)
        third = {
            fmt: export(again, tmp_path, shown, fmt, name=f"tres-{fmt.value}").read_bytes() for fmt in ExportFormat
        }
    finally:
        reopened.session.close()
    assert third == first


def test_the_stage_55_export_is_unchanged(world: World, tmp_path: Path) -> None:
    """The renderers of Stage 5.5 keep their column names and order, and the all-codings export is not the retrieval."""
    assert RETRIEVAL_CSV_COLUMNS[:21] == cq.CSV_COLUMNS[:21]
    assert RETRIEVAL_CSV_COLUMNS[-1] == "cita_referencia" and cq.CSV_COLUMNS[-1] == "cita_referencia"
    target = tmp_path / "todo.csv"
    outcome = export_coded_quotations(world.session, target, ExportFormat.CSV)
    assert isinstance(outcome, cq.ExportSummary) and outcome.codings == len(world.codings)
    header = target.read_bytes().decode().split("\r\n")[0]
    assert header == ",".join(f'"{c}"' for c in cq.CSV_COLUMNS)
    # The 21 shared columns of a retrieval row carry the same values as the Stage 5.5 row of the same coding.
    shared = {
        r["codificacion_id"]: r for r in csv.DictReader(io.StringIO(target.read_text(encoding="utf-8"), newline=""))
    }
    for row in csv_rows(export(world, tmp_path, shown_for(world, "R", True), ExportFormat.CSV)):
        old = shared[row["codificacion_id"]]
        assert {k: row[k] for k in cq.CSV_COLUMNS} == {k: old[k] for k in cq.CSV_COLUMNS}


# --- empty results, refusals and failures ----------


def test_an_empty_retrieval_is_a_normal_outcome_and_writes_nothing(world: World, tmp_path: Path) -> None:
    shown = shown_for(world, "S", True)  # nobody uses Sub in the fixture
    assert shown.is_empty
    for fmt in ExportFormat:
        target = tmp_path / f"vacio.{fmt.value}"
        assert export_retrieval(world.session, target, fmt, shown) == NothingRetrieved(fmt, False)
        assert not target.exists()
    nothing = RetrievalFilter.of(
        documents=DocumentFilter.of([], [AttributeCondition(world.sector, frozenset({"Nadie"}), False)])
    )
    outcome = export_retrieval(
        world.session, tmp_path / "f.md", ExportFormat.MARKDOWN, shown_for(world, "R", True, nothing)
    )
    assert outcome == NothingRetrieved(ExportFormat.MARKDOWN, True)
    assert list(tmp_path.glob("*.md")) == [] and not (tmp_path / "f.md").exists()


def refused(world: World, tmp_path: Path, shown: ShownRetrieval, name: str = "x.csv") -> ValidationError:
    target = tmp_path / name
    with pytest.raises(ValidationError) as caught:
        export_retrieval(world.session, target, ExportFormat.CSV, shown)
    assert caught.value.code is ErrorCode.CONSTRAINT_VIOLATION
    assert caught.value.detail == {"field": "retrieval_export", "reason": "retrieval_changed"}
    assert not target.exists() and list(tmp_path.glob("*.csv")) == []
    return caught.value


def test_a_new_coding_after_the_display_makes_the_snapshot_stale(world: World, tmp_path: Path) -> None:
    shown = shown_for(world, "O", False)
    apply_code(world.session, world.q["qb2"], world.codes["O"])  # now Otro also codes qb2
    refused(world, tmp_path, shown)


def test_a_removed_coding_after_the_display_makes_the_snapshot_stale(world: World, tmp_path: Path) -> None:
    shown = shown_for(world, "R", True)
    remove_coding(world.session, world.codings[("qa1", "H")], quotation_id=world.q["qa1"], code_id=world.codes["H"])
    refused(world, tmp_path, shown)


def test_a_changed_filter_membership_after_the_display_makes_the_snapshot_stale(world: World, tmp_path: Path) -> None:
    norte = RetrievalFilter.of(documents=DocumentFilter(frozenset({world.groups["Norte"]})))
    shown = shown_for(world, "R", True, norte)
    set_group_members(
        world.session,
        world.groups["Norte"],
        expected_members=[world.docs["A"], world.docs["B"]],
        members=[world.docs["A"]],
    )
    refused(world, tmp_path, shown)


def forged(shown: ShownRetrieval, **changes: Any) -> ShownRetrieval:
    """``shown`` with other fields in its ``CodeRetrieval`` (a panel that claims something else)."""
    return replace(shown, retrieval=replace(shown.retrieval, **changes))


def test_a_panel_that_differs_in_any_part_is_refused(world: World, tmp_path: Path) -> None:
    shown = shown_for(world, "R", True)
    quotations = shown.retrieval.quotations
    first = quotations[0]
    assert len(quotations) >= 3 and len(first.matched) >= 2
    match = first.matched[1]  # a subcode match (Hijo under Raiz)
    assert match.match is MatchKind.SUBCODE

    def with_first(**changes: Any) -> ShownRetrieval:
        return forged(shown, quotations=(replace(first, **changes), *quotations[1:]))

    def with_match(**changes: Any) -> ShownRetrieval:
        return with_first(matched=(first.matched[0], replace(match, **changes), *first.matched[2:]))

    for panel in (
        forged(shown, quotations=quotations[:-1]),  # a row fewer
        forged(shown, quotations=(*quotations, quotations[0])),  # a row more
        forged(shown, quotations=tuple(reversed(quotations))),  # another order
        with_first(matched=first.matched[:1]),  # another coding set for one quotation
        with_match(code_name="Otro nombre"),  # a renamed matching code
        with_match(depth=match.depth + 1),  # another depth
        with_match(path=("Raiz", "Intermedio", "Hijo")),  # another path
        with_match(match=MatchKind.DIRECT),  # another classification
        with_match(code_id=world.codes["N"]),  # another code
        with_first(view=replace(first.view, comment="otro comentario")),
        with_first(view=replace(first.view, text_snapshot="otro texto")),
        with_first(view=replace(first.view, start=CodePoint(first.view.start + 1))),
        with_first(view=replace(first.view, codings=first.view.codings[:-1])),  # another coding on the quotation
        forged(shown, total_quotations=shown.retrieval.total_quotations + 1),
        forged(shown, matching_codings=shown.retrieval.matching_codings - 1),
        forged(shown, direct_quotations=shown.retrieval.direct_quotations + 1),
        forged(shown, code_name="Otro"),
        forged(shown, descendant_codes=shown.retrieval.descendant_codes + 1),
        replace(shown, include_subcodes=False),  # a toggle that does not match what was displayed
    ):
        refused(world, tmp_path, panel)
    # The unchanged snapshot still exports.
    assert export(world, tmp_path, shown, ExportFormat.CSV).exists()
    filtered = shown_for(world, "R", True, RetrievalFilter.of([world.docs["A"]]))
    assert filtered.counts is not None
    for field_name in (
        "unfiltered_total_quotations",
        "documents_in_scope",
        "documents_total",
        "documents_with_results",
    ):
        value = getattr(filtered.counts, field_name)
        refused(world, tmp_path, replace(filtered, counts=replace(filtered.counts, **{field_name: value + 1})))


# --- the same ids and counts, other displayed metadata (A94-02), through real application operations ----------------


def node_of(world: World, key: str) -> Any:
    return next(n for n in code_hierarchy(world.session) if n.code_id == world.codes[key])


def ids_and_matches(shown: ShownRetrieval) -> list[tuple[str, list[str]]]:
    return [(q.view.quotation_id, [m.coding_id for m in q.matched]) for q in shown.retrieval.quotations]


def test_a_renamed_code_with_the_same_ids_and_counts_makes_the_snapshot_stale(world: World, tmp_path: Path) -> None:
    shown = shown_for(world, "R", True)
    edit_code(
        world.session,
        world.codes["H"],
        expected=node_of(world, "H"),
        name="Hijo renombrado",
        description="",
        color=None,
    )
    fresh = shown_for(world, "R", True)
    assert ids_and_matches(fresh) == ids_and_matches(shown)  # the same quotations and matching codings
    assert fresh.retrieval.matching_codings == shown.retrieval.matching_codings  # and the same counts
    refused(world, tmp_path, shown)
    assert export(world, tmp_path, fresh, ExportFormat.CSV).exists()  # the refreshed panel exports


def test_a_reparented_code_changes_depth_and_path_with_the_same_ids_and_counts(world: World, tmp_path: Path) -> None:
    middle = create_code(world.session, "Intermedio", parent_id=world.codes["R"])
    shown = shown_for(world, "R", True)  # the panel as it is after the new (unused) code exists
    assert export(world, tmp_path, shown, ExportFormat.CSV).exists()  # an unchanged snapshot exports
    move_code(world.session, world.codes["H"], expected=node_of(world, "H"), parent_id=middle)
    fresh = shown_for(world, "R", True)
    assert ids_and_matches(fresh) == ids_and_matches(shown)  # the same ids and the same matching codings, same order
    assert fresh.retrieval.matching_codings == shown.retrieval.matching_codings
    paths = {m.path for q in fresh.retrieval.quotations for m in q.matched}
    assert ("Raiz", "Intermedio", "Hijo") in paths and ("Raiz", "Hijo") not in paths  # the path and depth did change
    refused(world, tmp_path, shown)
    rows = csv_rows(export(world, tmp_path, fresh, ExportFormat.CSV, name="nuevo"))
    assert {r["ruta_codigo"] for r in rows if r["codigo_id"] == world.codes["H"]} == {"Raiz > Intermedio > Hijo"}


def test_another_coding_on_a_displayed_quotation_makes_the_snapshot_stale(world: World, tmp_path: Path) -> None:
    shown = shown_for(world, "R", False)  # Raiz only: qa1 and qb2
    apply_code(world.session, world.q["qb2"], world.codes["O"])  # not a matching code: membership is unchanged
    fresh = shown_for(world, "R", False)
    assert ids_and_matches(fresh) == ids_and_matches(shown)
    assert fresh.retrieval.matching_codings == shown.retrieval.matching_codings
    refused(world, tmp_path, shown)


def test_a_changed_quotation_comment_with_the_same_membership_makes_the_snapshot_stale(
    world: World, tmp_path: Path
) -> None:
    shown = shown_for(world, "O", False)
    conn = sqlite3.connect(world.path)
    conn.execute("UPDATE quotation SET comment = 'otro' WHERE id = ?", (world.q["qa3"],))
    conn.commit()
    conn.close()
    refused(world, tmp_path, shown)


def test_an_unchanged_snapshot_still_exports_in_every_format(world: World, tmp_path: Path) -> None:
    shown = shown_for(world, "R", True)
    for fmt in ExportFormat:
        assert export(world, tmp_path, shown, fmt, name=f"igual-{fmt.value}").exists()


# --- the CSV column criterios_filtro (A94-04) -------------------------------------------------------------------------


def criteria_cells(path: Path) -> set[str]:
    return {r["criterios_filtro"] for r in csv_rows(path)}


def test_the_filter_criteria_column_is_empty_without_a_filter_and_json_with_one(world: World, tmp_path: Path) -> None:
    assert (
        RETRIEVAL_CSV_COLUMNS[-1] == "cita_referencia"
        and RETRIEVAL_CSV_COLUMNS[-2] == "criterios_filtro"
        and RETRIEVAL_CSV_COLUMNS[-3] == "filtro_activo"
    )
    plain = export(world, tmp_path, shown_for(world, "R", True), ExportFormat.CSV, name="sin")
    assert criteria_cells(plain) == {""}
    norte = RetrievalFilter.of(documents=DocumentFilter(frozenset({world.groups["Norte"]})))
    cells = criteria_cells(export(world, tmp_path, shown_for(world, "R", True, norte), ExportFormat.CSV, name="con"))
    assert len(cells) == 1
    parsed = json.loads(next(iter(cells)))
    assert parsed == {
        "version": 1,
        "documentos": [],
        "grupos": [{"id": world.groups["Norte"], "nombre": "Norte"}],
        "atributos": [],
    }


def test_different_filters_with_identical_results_give_distinguishable_csv_files(world: World, tmp_path: Path) -> None:
    """Document A only, group Norte (A and B) and Sector = Salud (A) all return the same quotations for Otro."""
    by_document = RetrievalFilter.of([world.docs["A"]])
    by_group = RetrievalFilter.of(documents=DocumentFilter(frozenset({world.groups["Norte"]})))
    by_attribute = RetrievalFilter.of(
        documents=DocumentFilter.of([], [AttributeCondition(world.sector, frozenset({"Salud"}), False)])
    )
    files = {
        name: export(world, tmp_path, shown_for(world, "O", False, criteria), ExportFormat.CSV, name=name)
        for name, criteria in (("doc", by_document), ("grp", by_group), ("atr", by_attribute))
    }
    rows = {name: [(r["cita_id"], r["codificacion_id"]) for r in csv_rows(path)] for name, path in files.items()}
    assert rows["doc"] == rows["grp"] == rows["atr"] and rows["doc"]  # the same quotations and codings
    assert (
        len({next(iter(criteria_cells(path))) for path in files.values()}) == 3
    )  # the criteria column tells them apart
    assert len({path.read_bytes() for path in files.values()}) == 3


def test_document_group_and_attribute_criteria_round_trip_through_csv_and_json(world: World, tmp_path: Path) -> None:
    nbsp_value = "Salud" + NBSP
    set_document_attributes(world.session, world.docs["C"], expected_values={}, changes={world.sector: nbsp_value})
    values = frozenset({"Salud", "Educaci" + chr(0xF3) + "n", nbsp_value})
    criteria = RetrievalFilter.of(
        [world.docs["B"], world.docs["A"]],
        DocumentFilter.of([world.groups["Norte"]], [AttributeCondition(world.sector, values, True)]),
    )
    path = export(world, tmp_path, shown_for(world, "R", True, criteria), ExportFormat.CSV)
    (cell,) = criteria_cells(path)
    parsed = json.loads(cell)
    assert parsed["documentos"] == [{"id": world.docs["A"], "nombre": "A"}, {"id": world.docs["B"], "nombre": "B"}]
    assert parsed["grupos"] == [{"id": world.groups["Norte"], "nombre": "Norte"}]
    assert parsed["atributos"] == [
        {
            "id": world.sector,
            "nombre": "Sector",
            "tipo": "text",
            "valores": sorted(values),  # exact canonical text: the NBSP value stays distinct from "Salud"
            "sin_valor": True,
        }
    ]
    assert set(parsed["atributos"][0]["valores"]) == values
    assert cell == json.dumps(parsed, ensure_ascii=False, separators=(",", ":"), sort_keys=True)  # canonical form
    markdown = read(export(world, tmp_path, shown_for(world, "R", True, criteria), ExportFormat.MARKDOWN))
    assert "valores aceptados:" in markdown and "(sin valor)" in markdown


def test_the_criteria_column_is_deterministic_and_does_not_change_the_rows(world: World, tmp_path: Path) -> None:
    norte = RetrievalFilter.of(documents=DocumentFilter(frozenset({world.groups["Norte"]})))
    shown = shown_for(world, "R", True, norte)
    one = export(world, tmp_path, shown, ExportFormat.CSV, name="uno")
    two = export(world, tmp_path, shown, ExportFormat.CSV, name="dos")
    assert one.read_bytes() == two.read_bytes()
    rows = csv_rows(one)
    expected = oracle_rows(world.path, world.codes["R"], True, groups=set(norte.documents.group_ids))
    assert [(r["cita_id"], r["codificacion_id"], r["codigo_id"]) for r in rows] == [
        (e.quotation_id, e.coding_id, e.code_id) for e in expected
    ]  # the quotations and the matching codings are exactly the oracle's
    assert criteria_cells(one) == {rows[0]["criterios_filtro"]}  # the same cell on every row


def test_a_filter_name_that_looks_like_a_formula_cannot_start_the_cell(world: World, tmp_path: Path) -> None:
    """The cell is JSON: it starts with a brace, so a name like =1+1 can never be the first character of the cell."""
    group = create_document_group(world.session, "=1+1")
    set_group_members(world.session, group, expected_members=(), members=[world.docs["A"]])
    criteria = RetrievalFilter.of(documents=DocumentFilter(frozenset({group})))
    rows = csv_rows(export(world, tmp_path, shown_for(world, "R", True, criteria), ExportFormat.CSV))
    cell = rows[0]["criterios_filtro"]
    assert cell.startswith("{") and "criterios_filtro" not in rows[0]["celdas_protegidas"].split(";")
    assert json.loads(cell)["grupos"][0]["nombre"] == "=1+1"


def test_a_snapshot_for_another_code_than_the_one_displayed_is_refused(world: World, tmp_path: Path) -> None:
    shown = shown_for(world, "R", True)
    refused(world, tmp_path, replace(shown, code_id=world.codes["O"]))


def test_a_failed_retrieval_exports_nothing(world: World, tmp_path: Path) -> None:
    """A filter that names a group that no longer exists, an unknown code and a damaged hierarchy all fail closed."""
    shown = shown_for(world, "R", True)
    ghost = RetrievalFilter.of(
        documents=DocumentFilter(frozenset({DocumentGroupId("00000000-0000-4000-8000-000000000000")}))
    )
    for bad in (
        replace(shown, criteria=ghost),
        replace(shown, code_id=CodeId("00000000-0000-4000-8000-000000000001")),
    ):
        with pytest.raises(ValidationError) as caught:
            export_retrieval(world.session, tmp_path / "f.csv", ExportFormat.CSV, bad)
        assert caught.value.code is ErrorCode.REFERENCE_NOT_FOUND
    conn = sqlite3.connect(world.path)
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("UPDATE code SET parent_id = ? WHERE id = ?", (world.codes["N"], world.codes["R"]))  # a cycle
    conn.commit()
    conn.close()
    with pytest.raises(IntegrityError) as damaged:
        export_retrieval(world.session, tmp_path / "d.csv", ExportFormat.CSV, shown)
    assert damaged.value.code is ErrorCode.INVALID_STORED_RECORD
    assert list(tmp_path.glob("*.csv")) == []


def test_a_criteria_object_of_another_type_is_refused_before_reading(world: World, tmp_path: Path) -> None:
    shown = replace(shown_for(world, "R", False), criteria="no es un filtro")  # type: ignore[arg-type]
    with pytest.raises(ValidationError) as caught:
        export_retrieval(world.session, tmp_path / "t.csv", ExportFormat.CSV, shown)
    assert caught.value.detail == {"field": "retrieval_filter", "reason": "criteria_type"}


def test_a_snapshot_with_a_corrupted_quotation_is_an_integrity_error(world: World, tmp_path: Path) -> None:
    shown = shown_for(world, "O", False)
    conn = sqlite3.connect(world.path)
    conn.execute("UPDATE quotation SET text_snapshot = 'X' || substr(text_snapshot, 2) WHERE id = ?", (world.q["qa3"],))
    conn.commit()
    conn.close()
    with pytest.raises(AppError) as caught:
        export_retrieval(world.session, tmp_path / "c.csv", ExportFormat.CSV, shown)
    assert caught.value.code in {
        ErrorCode.SNAPSHOT_MISMATCH,
        ErrorCode.INVALID_STORED_RECORD,
        ErrorCode.CONSTRAINT_VIOLATION,
    }
    assert not (tmp_path / "c.csv").exists()


def test_the_target_rules_of_the_stage_55_export_apply(world: World, tmp_path: Path) -> None:
    shown = shown_for(world, "R", True)
    with pytest.raises(ValidationError) as suffix:
        export_retrieval(world.session, tmp_path / "x.txt", ExportFormat.CSV, shown)
    assert suffix.value.code is ErrorCode.INVALID_FILE_NAME and not (tmp_path / "x.txt").exists()
    target = tmp_path / "existe.md"
    target.write_text("no se toca", encoding="utf-8")
    with pytest.raises(StorageError) as exists:
        export_retrieval(world.session, target, ExportFormat.MARKDOWN, shown)
    assert exists.value.code is ErrorCode.ALREADY_EXISTS and target.read_text(encoding="utf-8") == "no se toca"


def test_the_project_is_not_modified_by_an_export(world: World, tmp_path: Path) -> None:
    before = (
        sql(world.path, "SELECT count(*) FROM coding")[0][0],
        sql(world.path, "SELECT count(*) FROM quotation")[0][0],
    )
    snapshot = hashlib.sha256(world.path.read_bytes()).hexdigest()
    for fmt in ExportFormat:
        export(world, tmp_path, shown_for(world, "R", True), fmt, name=f"ro-{fmt.value}")
    assert (
        sql(world.path, "SELECT count(*) FROM coding")[0][0],
        sql(world.path, "SELECT count(*) FROM quotation")[0][0],
    ) == before
    assert hashlib.sha256(world.path.read_bytes()).hexdigest() == snapshot


def test_the_renderers_are_pure_functions_of_the_snapshot(world: World) -> None:
    snapshot = retrieval_export(world.session, shown_for(world, "R", True))
    for render in (render_retrieval_markdown, render_retrieval_csv, render_retrieval_text):
        assert render(snapshot) == render(snapshot)
    assert snapshot.quotation_count == 5 and snapshot.coding_count == 7  # qa1 (2), qa2, qb1, qb2, qc1 (2)
    kinds = {
        c.match
        for d in snapshot.documents
        for q in d.quotations
        for c in q.codings
        if isinstance(c, RetrievedExportCoding)
    }
    assert kinds == {MatchKind.DIRECT, MatchKind.SUBCODE}


def test_an_empty_retrieval_has_no_document_sections(world: World) -> None:
    snapshot = retrieval_export(world.session, shown_for(world, "S", False))
    assert snapshot.documents == () and snapshot.coding_count == 0 and snapshot.quotation_count == 0


def test_every_quotation_id_returned_by_the_retrieval_is_exported_once_per_distinct_quotation(world: World) -> None:
    for code in ("R", "H", "O"):
        for include in (False, True):
            retrieval = retrieve_by_code(world.session, world.codes[code], include)
            snapshot = retrieval_export(world.session, shown_for(world, code, include))
            exported = [q.quotation_id for d in snapshot.documents for q in d.quotations]
            assert exported == [r.view.quotation_id for r in retrieval.quotations]
            assert len(exported) == len(set(exported))
            assert snapshot.coding_count == retrieval.matching_codings
