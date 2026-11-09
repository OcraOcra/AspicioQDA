r"""Stage A7.3 document-group benchmark: measurements only, never a pass/fail timing gate.

    python -I tools\groups_benchmark.py --scratch <new or empty folder outside the repository> --out <report.json>

Builds the Stage 6a large synthetic project (about 1.9 M and 1.0 M code point documents, 5,404 quotations; the build is
setup, not measured), then, in each of ``--runs`` (at least 3) comparable runs, copies the closed project, opens it,
adds ``--documents`` small synthetic documents in one transaction (setup) and times the group operations on that
session: creating ``--groups`` groups, adding members to each (additions only: no backup), the listing
(``document_groups``: first call, then repeated), and the destructive commands that take the mandatory verified backup
of the whole project first (rename, removing members, deleting a group). Every number is wall-clock milliseconds in this
process on this machine; the median, minimum and maximum over the runs are reported with what the project holds. The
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

from aspicioqda.app.groups import (
    create_document_group,
    delete_document_group,
    document_groups,
    edit_document_group,
    set_group_members,
)
from aspicioqda.app.session import ProjectSession, SessionOpened, session_store
from aspicioqda.domain.ids import DocumentId, RevisionId, new_id
from aspicioqda.domain.records import Document, SourceRevision, Timestamp
from aspicioqda.storage import repo
from aspicioqda.text.canonical import canonicalize
from aspicioqda.text.hashing import sha256_bytes, sha256_text
from aspicioqda.text.limits import TextLimits

STAMP = Timestamp("2026-11-04T09:15:00.250Z")


def ms(since: float) -> float:
    return (time.perf_counter() - since) * 1000.0


def add_small_documents(session: ProjectSession, count: int) -> list[DocumentId]:
    """Setup: ``count`` small synthetic documents in one transaction (a normal import would back up every time)."""
    store, author = session_store(session)
    ids: list[DocumentId] = []
    with store.transaction() as tx:
        for index in range(count):
            raw = f"Entrevista {index}\nTexto sintetico de prueba numero {index}.\n".encode()
            canonical = canonicalize(raw, TextLimits(max_input_bytes=4096, max_code_points=4096))
            doc = Document(DocumentId(new_id()), f"Documento {index:04d}", "", STAMP, author, STAMP, author)
            rev = SourceRevision(
                RevisionId(new_id()), doc.id, 1, raw, sha256_bytes(raw), "d.txt", "txt", None, "utf-8",
                canonical.had_bom, canonical.eol_style, canonical.text, sha256_text(canonical.text),
                canonical.cp_length, canonical.nfc_stable, STAMP,
            )  # fmt: skip
            repo.insert_document(tx, doc, rev)
            ids.append(doc.id)
    return ids


def one_run(template: Path, scratch: Path, index: int, documents: int, groups: int, per_group: int) -> dict[str, float]:
    copied = lp.copy_closed_project(template, scratch / f"run{index}")
    opened = ProjectSession.open(copied)
    if not isinstance(opened, SessionOpened):
        raise SystemExit(f"could not open the copy: {opened}")
    session = opened.session
    out: dict[str, float] = {}
    try:
        ids = add_small_documents(session, documents)
        started = time.perf_counter()
        group_ids = [create_document_group(session, f"Grupo {n:03d}", description="sintetico") for n in range(groups)]
        out["create groups|total_ms"] = ms(started)
        out["create groups|per_group_ms"] = out["create groups|total_ms"] / groups
        started = time.perf_counter()
        for n, group_id in enumerate(group_ids):
            members = [ids[(n * 7 + k) % len(ids)] for k in range(per_group)]
            set_group_members(session, group_id, expected_members=(), members=members)
        out["add members (no backup)|total_ms"] = ms(started)
        out["add members (no backup)|per_group_ms"] = out["add members (no backup)|total_ms"] / groups
        started = time.perf_counter()
        overview = document_groups(session)
        out["list groups|first_ms"] = ms(started)
        later = []
        for _ in range(5):
            started = time.perf_counter()
            document_groups(session)
            later.append(ms(started))
        out["list groups|repeat_median_ms"] = statistics.median(later)
        out["groups"] = float(len(overview))
        out["memberships"] = float(sum(g.member_count for g in overview))
        out["documents"] = float(len(ids) + 3)  # the small ones plus the three of the large project
        target = overview[0]
        started = time.perf_counter()
        edit_document_group(session, target.group_id, expected=target, name="Grupo renombrado", description="otro")
        out["rename (verified backup first)|ms"] = ms(started)
        target = next(g for g in document_groups(session) if g.group_id == target.group_id)
        started = time.perf_counter()
        set_group_members(session, target.group_id, expected_members=target.member_ids, members=target.member_ids[:-5])
        out["remove 5 members (backup, reused or new)|ms"] = ms(started)
        victim = document_groups(session)[1]
        started = time.perf_counter()
        delete_document_group(session, victim.group_id, expected=victim)
        out["delete a group (backup, reused or new)|ms"] = ms(started)
        out["deleted group members"] = float(victim.member_count)
    finally:
        session.close()
    return out


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scratch", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--documents", type=int, default=300)
    parser.add_argument("--groups", type=int, default=40)
    parser.add_argument("--per-group", type=int, default=60)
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
        runs.append(one_run(project.path, scratch, index, args.documents, args.groups, args.per_group))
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
        "tool": "tools/groups_benchmark.py (Stage A7.3)",
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "python": sys.version.split()[0],
        "os": platform.platform(),
        "corpus": {"main_sha256": lc.PINNED["main"]["sha256"], "paragraph_sha256": lc.PINNED["paragraph"]["sha256"]},
        "template_project_mib": round(project.file_bytes / 1024**2, 2),
        "setup": {"small_documents": args.documents, "groups": args.groups, "members_per_group": args.per_group},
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
