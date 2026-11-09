r"""Stage A7.4 attribute benchmark: measurements only, never a pass/fail timing gate.

    python -I tools\attributes_benchmark.py --scratch <new or empty folder outside the repository> --out <report.json>

Builds the Stage 6a large synthetic project (about 1.9 M and 1.0 M code point documents, 5,404 quotations; the build is
setup, not measured), then, in each of ``--runs`` (at least 3) comparable runs, copies the closed project, opens it,
adds ``--documents`` small synthetic documents in one transaction (setup) and times the attribute operations on
that session:
defining ``--attributes`` attributes of the four types, listing the definitions, reading one document's attributes,
assigning all of one document's values in one batch (additions only: no backup), assigning the same batch to every small
document (setup of the destructive measurements, also timed in total), and the commands that take the mandatory verified
backup of the whole project first (overwriting the values of one document, clearing them, renaming a definition,
deleting a definition with its values). Finally the session is closed and the project reopened: the reopening, and the
reading of the definitions and of one document's attributes right after it, are timed. Every number is wall-clock
milliseconds in this process on this machine; the median, minimum and maximum over the runs are reported. The
destructive commands include the backup (which hashes the 11 MiB corpus), so they are reported apart. No thresholds.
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
from groups_benchmark import add_small_documents  # type: ignore[import-not-found]

from aspicioqda.app.attributes import (
    attribute_definitions,
    create_attribute,
    delete_attribute,
    document_attributes,
    edit_attribute,
    set_document_attributes,
)
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.ids import AttributeId

KINDS = (AttributeType.TEXT, AttributeType.NUMBER, AttributeType.DATE, AttributeType.BOOLEAN)


def ms(since: float) -> float:
    return (time.perf_counter() - since) * 1000.0


def value_for(kind: AttributeType, position: int, variant: int) -> str:
    """A canonical synthetic value of ``kind`` (``variant`` makes a different value for the overwrite measurement)."""
    if kind is AttributeType.TEXT:
        return f"Texto sintetico {position} variante {variant}"
    if kind is AttributeType.NUMBER:
        return f"{position * 3 + variant}.{variant + 1}"
    if kind is AttributeType.DATE:
        return f"20{10 + position % 15:02d}-{1 + position % 12:02d}-{1 + (position + variant) % 28:02d}"
    return "true" if (position + variant) % 2 == 0 else "false"


def one_run(template: Path, scratch: Path, index: int, documents: int, attributes: int) -> dict[str, float]:
    copied = lp.copy_closed_project(template, scratch / f"run{index}")
    opened = ProjectSession.open(copied)
    if not isinstance(opened, SessionOpened):
        raise SystemExit(f"could not open the copy: {opened}")
    session = opened.session
    out: dict[str, float] = {}
    try:
        docs = add_small_documents(session, documents)
        started = time.perf_counter()
        ids: list[tuple[AttributeId, AttributeType]] = []
        for n in range(attributes):
            kind = KINDS[n % 4]
            ids.append((create_attribute(session, f"Atributo {n:03d}", kind, description="sintetico"), kind))
        out["create attributes|total_ms"] = ms(started)
        out["create attributes|per_attribute_ms"] = out["create attributes|total_ms"] / attributes
        first = docs[0]
        batch = {attribute_id: value_for(kind, 0, 0) for attribute_id, kind in ids}
        started = time.perf_counter()
        set_document_attributes(session, first, expected_values={}, changes=batch)
        out["assign one document, all attributes (no backup)|ms"] = ms(started)
        started = time.perf_counter()
        for position, doc in enumerate(docs[1:], start=1):
            set_document_attributes(
                session,
                doc,
                expected_values={},
                changes={attribute_id: value_for(kind, position, 0) for attribute_id, kind in ids},
            )
        total = ms(started)
        out["assign every small document (no backup)|total_ms"] = total
        out["assign every small document (no backup)|per_document_ms"] = total / (len(docs) - 1)
        started = time.perf_counter()
        definitions = attribute_definitions(session)
        out["list definitions|first_ms"] = ms(started)
        later = []
        for _ in range(5):
            started = time.perf_counter()
            attribute_definitions(session)
            later.append(ms(started))
        out["list definitions|repeat_median_ms"] = statistics.median(later)
        later = []
        for doc in docs[:5]:
            started = time.perf_counter()
            view = document_attributes(session, doc)
            later.append(ms(started))
        out["read one document's attributes|median_ms"] = statistics.median(later)
        out["definitions"] = float(len(definitions))
        out["values"] = float(sum(a.value_count for a in definitions))
        out["documents"] = float(len(docs) + 3)  # the small ones plus the three of the large project
        stored = view.stored
        started = time.perf_counter()
        set_document_attributes(
            session,
            first,
            expected_values=document_attributes(session, first).stored,
            changes={attribute_id: value_for(kind, 0, 1) for attribute_id, kind in ids},
        )
        out["overwrite one document, all attributes (verified backup first)|ms"] = ms(started)
        current = document_attributes(session, first).stored
        started = time.perf_counter()
        set_document_attributes(
            session, first, expected_values=current, changes={attribute_id: None for attribute_id, _kind in ids}
        )
        out["clear one document, all attributes (verified backup first)|ms"] = ms(started)
        target = attribute_definitions(session)[0]
        started = time.perf_counter()
        edit_attribute(session, target.attribute_id, expected=target, name="Atributo renombrado", description="otro")
        out["rename a definition (verified backup first)|ms"] = ms(started)
        victim = attribute_definitions(session)[1]
        started = time.perf_counter()
        deleted = delete_attribute(session, victim.attribute_id, expected=victim)
        out["delete a definition and its values (verified backup first)|ms"] = ms(started)
        out["deleted values"] = float(deleted.removed_values)
        out["stored values of a document (check)"] = float(len(stored))
    finally:
        session.close()
    started = time.perf_counter()
    reopened = ProjectSession.open(copied)
    out["reopen the project (includes its open backup)|ms"] = ms(started)
    if not isinstance(reopened, SessionOpened):
        raise SystemExit(f"could not reopen the copy: {reopened}")
    try:
        started = time.perf_counter()
        attribute_definitions(reopened.session)
        out["after reopening: list definitions|ms"] = ms(started)
        started = time.perf_counter()
        document_attributes(reopened.session, docs[1])
        out["after reopening: read one document's attributes|ms"] = ms(started)
    finally:
        reopened.session.close()
    return out


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scratch", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--documents", type=int, default=300)
    parser.add_argument("--attributes", type=int, default=20)
    args = parser.parse_args(argv)
    if args.runs < 3:
        raise SystemExit("--runs must be at least 3")
    scratch = Path(args.scratch).resolve()
    repository = Path(__file__).resolve().parents[1]
    if repository in scratch.parents or scratch == repository:
        raise SystemExit("--scratch must be outside the repository")
    if scratch.exists() and any(scratch.iterdir()):
        raise SystemExit(f"--scratch must be a new or empty folder: {scratch}")
    scratch.mkdir(parents=True, exist_ok=True)
    print("building the large project (setup, not measured) ...", flush=True)
    project = lp.build_large_project(scratch / "plantilla" / "grande.aspicio", scratch / "fuentes")
    runs: list[dict[str, float]] = []
    for index in range(1, args.runs + 1):
        print(f"run {index} of {args.runs} ...", flush=True)
        runs.append(one_run(project.path, scratch, index, args.documents, args.attributes))
    metrics: list[dict[str, Any]] = []
    for key in sorted({key for run in runs for key in run}):
        values = [run[key] for run in runs if key in run]
        metrics.append(
            {
                "id": key,
                "median": round(statistics.median(values), 2),
                "min": round(min(values), 2),
                "max": round(max(values), 2),
                "runs": [round(v, 2) for v in values],
            }
        )
    report = {
        "tool": "tools/attributes_benchmark.py (Stage A7.4)",
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "python": sys.version.split()[0],
        "os": platform.platform(),
        "corpus": {"main_sha256": lc.PINNED["main"]["sha256"], "paragraph_sha256": lc.PINNED["paragraph"]["sha256"]},
        "template_project_mib": round(project.file_bytes / 1024**2, 2),
        "setup": {"small_documents": args.documents, "attributes": args.attributes},
        "runs": args.runs,
        "metrics": metrics,
        "method": (
            "fresh copy of the closed project per run; small documents added in one setup transaction; wall clock in "
            "this process; destructive commands include the verified backup of the whole project; no thresholds"
        ),
    }
    Path(args.out).write_bytes((json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    print(f"report written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
