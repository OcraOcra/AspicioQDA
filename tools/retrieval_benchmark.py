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
"""

import argparse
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

from aspicioqda.app.queries import coded_quotations
from aspicioqda.app.retrieval import retrieve_by_code
from aspicioqda.app.session import ProjectSession, SessionOpened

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


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scratch", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--runs", type=int, default=5)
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
