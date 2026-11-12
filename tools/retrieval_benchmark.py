r"""Stage 6b retrieval benchmark: measurements only, never a pass/fail timing gate.

    python -I tools\retrieval_benchmark.py --scratch <new or empty folder outside the repository> --out <report.json>

Builds the Stage 6a large synthetic project (about 1.9 M and 1.0 M code point documents, 5,404 quotations, 5,890
codings, 26 codes in three levels; the build is setup, not measured), then, in each of ``--runs`` (at least 5)
comparable runs, opens a fresh copy of the closed project and times ``retrieve_by_code`` for representative codes with
and without subcodes (and the existing direct-only ``coded_quotations`` for comparison). Each case is timed twice in a
run: the first call (colder: statement and page caches of that session) and a second call. Every number is wall-clock
milliseconds in this process on this machine; medians, minima and maxima over the runs are reported, with the
result sizes. That the results equal an independent oracle computed from the generator's plan is checked by
``tests/app/test_app_retrieval_large.py``, not here.

``--context`` (A9.3b) measures ``app.context.quotation_context`` instead, on the same project: planned quotations of
the 1.9 M code point multi-paragraph document and the 1.0 M code point single-paragraph document, against the current
revision and then against a private copy that holds a newer revision (historical quotations). Per case it times the
whole query and, for the breakdown, the steps the query performs one by one (loading the quotation, loading and
digest-verifying the quotation's revision, loading the current revision in full (no longer part of the query
since A9.3b.1, kept as the comparison), the metadata-only current sequence lookup that replaced it, one SHA-256 of
the text, and ``context_window`` with its own digest check), plus how many times a revision text is hashed per
query. Measurements only.
"""

import argparse
import hashlib
import json
import platform
import statistics
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import large_corpus as lc  # type: ignore[import-not-found]
import large_project as lp  # type: ignore[import-not-found]

from aspicioqda.app.context import quotation_context
from aspicioqda.app.queries import coded_quotations, current_revision_text
from aspicioqda.app.retrieval import retrieve_by_code
from aspicioqda.app.session import ProjectSession, SessionOpened, session_store
from aspicioqda.domain import records
from aspicioqda.domain.ids import RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.storage import repo
from aspicioqda.text import context as text_context
from aspicioqda.text.context import context_window
from aspicioqda.text.hashing import sha256_text

CONTEXT_SAMPLE = 20

CASES: tuple[tuple[str, str, bool], ...] = (
    ("leaf Salario", "Salario", False),
    ("leaf Salario, with subcodes (no descendants)", "Salario", True),
    ("middle Condiciones", "Condiciones", False),
    ("middle Condiciones, with subcodes", "Condiciones", True),
    ("root Trabajo", "Trabajo", False),
    ("root Trabajo, with subcodes", "Trabajo", True),
    ("root Comunidad, with subcodes", "Comunidad", True),
)


def median(values: list[float]) -> float:
    return round(statistics.median(values), 2)


def one_run(template: Path, scratch: Path, index: int, code_ids: dict[str, Any]) -> dict[str, Any]:
    copied = lp.copy_closed_project(template, scratch / f"run{index}")
    started = time.perf_counter()
    opened = ProjectSession.open(copied)
    if not isinstance(opened, SessionOpened):
        raise SystemExit(f"could not open the copy: {opened}")
    out: dict[str, Any] = {"open_ms": (time.perf_counter() - started) * 1000.0}
    session = opened.session
    try:
        for label, name, include in CASES:
            first = time.perf_counter()
            result = retrieve_by_code(session, code_ids[name], include)
            out[f"{label}|first_ms"] = (time.perf_counter() - first) * 1000.0
            second = time.perf_counter()
            retrieve_by_code(session, code_ids[name], include)
            out[f"{label}|second_ms"] = (time.perf_counter() - second) * 1000.0
            out[f"{label}|quotations"] = float(result.total_quotations)
            out[f"{label}|matching_codings"] = float(result.matching_codings)
        reference = time.perf_counter()
        direct = coded_quotations(session, code_ids["Salario"])
        out["existing coded_quotations, leaf Salario|ms"] = (time.perf_counter() - reference) * 1000.0
        out["existing coded_quotations, leaf Salario|quotations"] = float(len(direct))
    finally:
        session.close()
    return out


def _ms(started: float) -> float:
    return (time.perf_counter() - started) * 1000.0


def _count_text_hashes(session: ProjectSession, qid: Any, anchor: CpRange) -> int:
    """How many times one query hashes a revision text (the repository's digest check and the context engine's)."""
    hashed: list[int] = []
    real_records, real_context = getattr(records, "sha256_text"), getattr(text_context, "sha256_text")  # noqa: B009

    def counting(real: Any) -> Any:
        def wrapper(value: str) -> str:
            hashed.append(len(value))
            result: str = real(value)
            return result

        return wrapper

    setattr(records, "sha256_text", counting(real_records))  # noqa: B010
    setattr(text_context, "sha256_text", counting(real_context))  # noqa: B010
    try:
        quotation_context(session, qid, anchor)
    finally:
        setattr(records, "sha256_text", real_records)  # noqa: B010
        setattr(text_context, "sha256_text", real_context)  # noqa: B010
    return len(hashed)


def _context_cases(session: ProjectSession, project: Any, label: str, out: dict[str, list[float]]) -> None:
    """Time the query and its parts for a sample of planned quotations of both large documents."""
    store, _author = session_store(session)
    for name, facts, corpus in (
        ("main 1.9M", project.main, lc.main_corpus()),
        ("paragraph 1.0M", project.paragraph, lc.paragraph_corpus()),
    ):
        plan = corpus.quotations[:: max(1, len(corpus.quotations) // CONTEXT_SAMPLE)][:CONTEXT_SAMPLE]
        for planned in plan:
            qid = facts.quotation_ids[planned.index]
            anchor = CpRange(facts.revision_id, facts.text_sha256, CodePoint(planned.start), CodePoint(planned.end))
            key = f"{name} {label}|"

            def add(part: str, value: float, key: str = key) -> None:
                out.setdefault(key + part, []).append(value)

            started = time.perf_counter()
            result = quotation_context(session, qid, anchor)
            add("whole query ms", _ms(started))
            assert result.is_current_revision is (label == "current")
            add("text hashes per query", float(_count_text_hashes(session, qid, anchor)))
            with store.read() as read:
                started = time.perf_counter()
                quotation = repo.get_quotation(read, qid)
                add("load quotation ms", _ms(started))
                assert quotation is not None
                started = time.perf_counter()
                revision = repo.get_revision(read, quotation.anchor.revision_id)
                add("load + verify quotation revision ms", _ms(started))
                assert revision is not None
                started = time.perf_counter()
                repo.get_current_revision(read, quotation.document_id)
                add("load + verify current revision ms", _ms(started))
                started = time.perf_counter()
                seq = repo.get_current_revision_seq(read, quotation.document_id)
                add("current revision sequence lookup ms", _ms(started))
                assert seq == result.revision_seq + (0 if label == "current" else 1)
            started = time.perf_counter()
            same = revision.text[quotation.anchor.start : quotation.anchor.end] == quotation.text_snapshot
            add("snapshot slice compare ms", _ms(started))
            assert same
            started = time.perf_counter()
            sha256_text(revision.text)
            add("one SHA-256 of the text ms", _ms(started))
            started = time.perf_counter()
            context_window(revision.text, quotation.anchor)
            add("context_window incl. its digest ms", _ms(started))


def _add_newer_revision(session: ProjectSession, project: Any) -> None:
    store, _author = session_store(session)
    for facts in (project.main, project.paragraph):
        previous = current_revision_text(session, facts.document_id)
        text = previous.text + "\nrevision posterior"
        digest = hashlib.sha256(text.encode()).hexdigest()
        with store.transaction() as tx:
            tx.execute(
                "INSERT INTO source_revision SELECT ?, document_id, ?, ?, ?, original_filename, source_format,"
                " extractor_version, encoding, had_bom, eol_style, ?, ?, ?, nfc_stable, created_at"
                " FROM source_revision WHERE id = ?",
                (
                    RevisionId(new_id()),
                    previous.seq + 1,
                    text.encode(),
                    digest,
                    text,
                    digest,
                    len(text),
                    previous.revision_id,
                ),
            )


def context_run(template: Path, scratch: Path, index: int, project: Any) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    copied = lp.copy_closed_project(template, scratch / f"ctx{index}")
    opened = ProjectSession.open(copied)
    if not isinstance(opened, SessionOpened):
        raise SystemExit(f"could not open the copy: {opened}")
    session = opened.session
    try:
        _context_cases(session, project, "current", out)
        _add_newer_revision(session, project)
        _context_cases(session, project, "historical", out)
    finally:
        session.close()
    return out


def context_report(args: argparse.Namespace, scratch: Path, project: Any) -> int:
    per_run: list[dict[str, list[float]]] = []
    for index in range(1, args.runs + 1):
        print(f"context run {index} of {args.runs} ...", flush=True)
        per_run.append(context_run(project.path, scratch, index, project))
    metrics = []
    for key in sorted(per_run[0]):
        medians = [statistics.median(run[key]) for run in per_run]  # one median per run, over the sampled quotations
        everything = [v for run in per_run for v in run[key]]
        metrics.append(
            {
                "id": key,
                "median of run medians": round(statistics.median(medians), 3),
                "min": round(min(everything), 3),
                "max": round(max(everything), 3),
                "samples": len(everything),
            }
        )
    report = {
        "tool": "tools/retrieval_benchmark.py --context (A9.3b)",
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "python": sys.version.split()[0],
        "os": platform.platform(),
        "corpus": {"main_sha256": lc.PINNED["main"]["sha256"], "paragraph_sha256": lc.PINNED["paragraph"]["sha256"]},
        "runs": args.runs,
        "quotations_per_document_per_run": CONTEXT_SAMPLE,
        "metrics": metrics,
        "method": (
            "fresh copy of the closed project and a fresh session per run; per run the sampled planned quotations are "
            "queried against the current revision, then a newer revision is added and they are queried again "
            "(historical); the whole query is each quotation's first call; wall clock in this process; no thresholds"
        ),
    }
    Path(args.out).write_bytes((json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    print(f"report written to {args.out}")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scratch", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--context", action="store_true", help="measure app.context.quotation_context (A9.3b) instead")
    args = parser.parse_args(argv)
    if args.runs < 5:
        raise SystemExit("--runs must be at least 5")
    scratch = Path(args.scratch).resolve()
    repo = Path(__file__).resolve().parents[1]
    if repo in scratch.parents or scratch == repo:
        raise SystemExit("--scratch must be outside the repository")
    if scratch.exists() and any(scratch.iterdir()):
        raise SystemExit(f"--scratch must be a new or empty folder: {scratch}")
    scratch.mkdir(parents=True, exist_ok=True)
    print("building the large project (setup, not measured) ...", flush=True)
    project = lp.build_large_project(scratch / "plantilla" / "grande.aspicio", scratch / "fuentes")
    if args.context:
        return context_report(args, scratch, project)
    runs = []
    for index in range(1, args.runs + 1):
        print(f"run {index} of {args.runs} ...", flush=True)
        runs.append(one_run(project.path, scratch, index, project.code_ids))
    metrics = []
    for key in sorted(runs[0]):
        values = [run[key] for run in runs]
        metrics.append(
            {
                "id": key,
                "median": median(values),
                "min": round(min(values), 2),
                "max": round(max(values), 2),
                "runs": [round(v, 2) for v in values],
            }
        )
    report = {
        "tool": "tools/retrieval_benchmark.py (Stage 6b)",
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "python": sys.version.split()[0],
        "os": platform.platform(),
        "corpus": {"main_sha256": lc.PINNED["main"]["sha256"], "paragraph_sha256": lc.PINNED["paragraph"]["sha256"]},
        "codings": project.coding_count,
        "runs": args.runs,
        "metrics": metrics,
        "method": (
            "fresh copy of the closed project and a fresh session per run; each case timed twice (first = colder, "
            "second = warm); wall clock in this process; no thresholds"
        ),
    }
    Path(args.out).write_bytes((json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    print(f"report written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
