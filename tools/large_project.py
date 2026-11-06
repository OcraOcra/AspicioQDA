"""Stage 6a: build the large synthetic project used by the viewer validation tests and the benchmark.

A closed project file with three documents (the ~1.9 M code point main corpus, the one-paragraph corpus and a short
second document), a three-level codebook, 5,000 + 400 + 4 planned quotations and their codings. Synthetic data only.

How it is built (and why it is not simply 5,400 calls to ``create_quotation``):

* The documents are imported through the real import command (including its mandatory pre-import backup), the codes
  are created through ``create_code``, and a **verified sample** of quotations (every embedded baseline range, the
  first cluster-splitting ranges and a few others) is created through ``create_quotation`` / ``apply_code``, so the
  production command path is exercised on the large document and its reports are returned for comparison.
* ``create_quotation`` costs about one second on a 1.9 M code point document (it segments the whole text into grapheme
  clusters on every call; measured, see the Stage 6a evidence), so the remaining ~5,400 quotations and their codings
  are written with ``repo.insert_quotation`` / ``repo.insert_coding`` in batched transactions of
  ``BATCH`` quotations. These are the repository functions the commands use: they re-check every reference, digest,
  range and snapshot inside the transaction, and SQLite enforces all constraints. Only the per-call grapheme report is
  skipped (the generator's own cluster log is compared with the segmenter in the tests instead).

The project is closed when ``build_large_project`` returns; tests copy the closed file (supported, DATA_MODEL §5).
"""

import shutil
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from aspicioqda.app import commands
from aspicioqda.app.commands import QuotationReport
from aspicioqda.app.session import ProjectSession, SessionOpened, session_store
from aspicioqda.domain.ids import AuthorId, CodeId, CodingId, DocumentId, QuotationId, RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.records import Coding, Quotation, utc_now
from aspicioqda.storage import repo

sys.path.insert(0, str(Path(__file__).resolve().parent))  # large_corpus.py sits beside this file
import large_corpus as lc  # type: ignore[import-not-found]

BATCH: Final = 250
MAIN_NAME: Final = "Entrevistas grandes"
PARAGRAPH_NAME: Final = "P\u00e1rrafo \u00fanico"
SMALL_NAME: Final = "Otra entrevista"
AUTHOR_NAME: Final = "Autora sint\u00e9tica"
PROJECT_NAME: Final = "Proyecto grande sint\u00e9tico"


@dataclass(frozen=True, slots=True)
class DocumentFacts:
    name: str
    document_id: DocumentId
    revision_id: RevisionId
    text_sha256: str
    cp_length: int
    #: Quotation id of each planned quotation, by plan index.
    quotation_ids: tuple[QuotationId, ...]
    #: Plan indices created through the real ``create_quotation`` command, with the report it returned.
    command_reports: dict[int, QuotationReport] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class LargeProject:
    path: Path
    main: DocumentFacts
    paragraph: DocumentFacts
    small: DocumentFacts
    code_ids: dict[str, CodeId]
    coding_count: int
    file_bytes: int
    #: Wall-clock seconds by build phase (setup cost, not viewer performance).
    timings: dict[str, float]


def _sample_indices(corpus: lc.Corpus, count: int) -> list[int]:
    """Plan indices created through the real command: all baseline ranges, then the first ranges of the kinds that
    matter most (cluster splits, astral edges, identical ranges), up to ``count``."""
    chosen = [q.index for q in corpus.quotations if q.kind.startswith("baseline:")]
    for kind in ("split_end", "split_start", "astral_end", "identical", "nested_outer"):
        chosen += [q.index for q in corpus.quotations if q.kind == kind][:3]
    return sorted(set(chosen))[:count]


def insert_planned_batch(
    store: Any,
    author: AuthorId,
    document_id: DocumentId,
    revision_id: RevisionId,
    text_sha256: str,
    text: str,
    planned: Sequence[lc.PlannedQuotation],
    code_ids: dict[str, CodeId],
) -> tuple[dict[int, QuotationId], int]:
    """TEST FIXTURE ONLY (Stage 6a, approved exemption): write ``planned`` quotations and their codings in ONE
    transaction through ``repo.insert_quotation`` / ``repo.insert_coding``, the functions the commands use. They
    re-check every reference, digest, range and snapshot; this skips only the per-call grapheme report. It is not an
    application command and is never used by the application: it exists because ``create_quotation`` costs about a
    second per call on the 1.9 M code point document. ``tests/app/test_app_large_document.py`` compares its records with
    those of the real commands."""
    now = utc_now()
    made: dict[int, QuotationId] = {}
    codings = 0
    with store.transaction() as tx:
        for item in planned:
            anchor = CpRange(revision_id, text_sha256, CodePoint(item.start), CodePoint(item.end))
            quotation = Quotation(
                QuotationId(new_id()), document_id, anchor, text[item.start : item.end], "", now, author, now, author
            )
            repo.insert_quotation(tx, quotation)
            made[item.index] = quotation.id
            for code in item.codes:
                repo.insert_coding(tx, Coding(CodingId(new_id()), quotation.id, code_ids[code], now, author))
                codings += 1
    return made, codings


def _build_document(
    session: ProjectSession,
    scratch: Path,
    name: str,
    file_name: str,
    corpus: lc.Corpus,
    code_ids: dict[str, CodeId],
    sample: list[int],
    timings: dict[str, float],
) -> tuple[DocumentFacts, int]:
    source = scratch / file_name
    source.write_bytes(corpus.text.encode("utf-8"))
    started = time.perf_counter()
    report = commands.import_text_document(session, source, name=name)
    timings[f"import {corpus.name}"] = time.perf_counter() - started
    if report.text_sha256 != corpus.sha256 or report.cp_length != corpus.cp_length:
        raise AssertionError("the imported revision differs from the generated corpus")
    store, author = session_store(session)
    ids: dict[int, QuotationId] = {}
    reports: dict[int, QuotationReport] = {}
    codings = 0

    started = time.perf_counter()
    for index in sample:  # the real command path
        planned = corpus.quotations[index]
        made = commands.create_quotation(session, report.document_id, planned.start, planned.end)
        ids[index] = made.quotation_id
        reports[index] = made
        for code in planned.codes:
            commands.apply_code(session, made.quotation_id, code_ids[code])
            codings += 1
    timings[f"command sample {corpus.name}"] = time.perf_counter() - started

    started = time.perf_counter()
    remaining = [q for q in corpus.quotations if q.index not in ids]
    for offset in range(0, len(remaining), BATCH):
        batch_ids, batch_codings = insert_planned_batch(
            store, author, report.document_id, report.revision_id, report.text_sha256, corpus.text,
            remaining[offset : offset + BATCH], code_ids,
        )  # fmt: skip
        ids.update(batch_ids)
        codings += batch_codings
    timings[f"batched quotations {corpus.name}"] = time.perf_counter() - started
    facts = DocumentFacts(
        name,
        report.document_id,
        report.revision_id,
        report.text_sha256,
        report.cp_length,
        tuple(ids[i] for i in range(len(corpus.quotations))),
        reports,
    )
    return facts, codings


def build_large_project(path: Path, scratch: Path, *, sample_size: int = 40) -> LargeProject:
    """Create the closed project ``path`` (``scratch`` holds the source text files; both must be new/empty places)."""
    scratch.mkdir(parents=True, exist_ok=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    timings: dict[str, float] = {}
    total = time.perf_counter()
    main_corpus = lc.main_corpus()
    paragraph_corpus = lc.paragraph_corpus()
    created = ProjectSession.create(path, project_name=PROJECT_NAME, author_name=AUTHOR_NAME)
    if not isinstance(created, SessionOpened):
        raise AssertionError(f"could not create the project: {created}")
    session = created.session
    try:
        started = time.perf_counter()
        code_ids: dict[str, CodeId] = {}
        for root_name, mids in lc.CODE_TREE:
            root_id = commands.create_code(session, root_name)
            code_ids[root_name] = root_id
            for mid_name, leaves in mids:
                mid_id = commands.create_code(session, mid_name, parent_id=root_id)
                code_ids[mid_name] = mid_id
                for leaf in leaves:
                    code_ids[leaf] = commands.create_code(session, leaf, parent_id=mid_id)
        timings["codes"] = time.perf_counter() - started

        main, main_codings = _build_document(
            session, scratch, MAIN_NAME, "entrevistas_grandes.txt", main_corpus, code_ids,
            _sample_indices(main_corpus, sample_size), timings,
        )  # fmt: skip
        paragraph, paragraph_codings = _build_document(
            session, scratch, PARAGRAPH_NAME, "parrafo_unico.txt", paragraph_corpus, code_ids,
            _sample_indices(paragraph_corpus, 3), timings,
        )  # fmt: skip
        small_path = scratch / "otra_entrevista.txt"
        small_path.write_bytes(lc.SMALL_DOCUMENT.encode("utf-8"))
        started = time.perf_counter()
        small_report = commands.import_text_document(session, small_path, name=SMALL_NAME)
        small_ids: list[QuotationId] = []
        small_codings = 0
        for start, end, codes in lc.small_quotations():
            made = commands.create_quotation(session, small_report.document_id, start, end)
            small_ids.append(made.quotation_id)
            for code in codes:
                commands.apply_code(session, made.quotation_id, code_ids[code])
                small_codings += 1
        timings["small document"] = time.perf_counter() - started
        small = DocumentFacts(
            SMALL_NAME,
            small_report.document_id,
            small_report.revision_id,
            small_report.text_sha256,
            small_report.cp_length,
            tuple(small_ids),
        )
    finally:
        session.close()
    timings["total"] = time.perf_counter() - total
    return LargeProject(
        path,
        main,
        paragraph,
        small,
        code_ids,
        main_codings + paragraph_codings + small_codings,
        path.stat().st_size,
        timings,
    )


def copy_closed_project(template: Path, destination_folder: Path) -> Path:
    """A copy of the closed project file in a new folder (copying a *closed* project is supported)."""
    destination_folder.mkdir(parents=True, exist_ok=True)
    target = destination_folder / template.name
    shutil.copy2(template, target)
    return target
