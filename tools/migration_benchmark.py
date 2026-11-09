r"""Stage A7.2c migration benchmark: measurements only, never a pass/fail timing gate.

    python -I tools\migration_benchmark.py --scratch <new or empty folder outside the repository> --out <report.json>

Builds the Stage 6a large synthetic project as a genuine **schema-v1** project (setup, not measured: the production
creation code runs with the current version named 1 for the duration of the build only), then, in each of ``--runs``
comparable runs, copies the closed project and times the migration workflow on the fresh copy:

- ``assess``: ``ProjectSession.assess_migration`` (read-only source validation: opening safeguards, exact schema,
  ``integrity_check``, ``foreign_key_check`` and ``check_full_v1``), on its own;
- ``migrate_and_open`` (the whole operation), split into its components by timing the real functions it calls:
  the migration engine's source opening and validation (``_open_for_migration``), the verified backup
  (``_take_pre_migration_backup``, with the engine's own copy and verify times), the application source check
  (``_check_source``), the migration step's transaction (``_apply_step``), opening the migrated file, the post-commit
  full integrity check (``_verify_migrated``) and the protective on-open backup (``_protect_on_open``).

Every number is wall-clock milliseconds in this process on this machine; the median, minimum and maximum over the runs
are reported, together with what the project holds. The components are measured inside the total, so they add up to
slightly less than it. No thresholds are invented.
"""

import argparse
import json
import platform
import statistics
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import large_corpus as lc  # type: ignore[import-not-found]
import large_project as lp  # type: ignore[import-not-found]

from aspicioqda.app import session as session_module
from aspicioqda.app.session import MigrationOffer, ProjectSession, SessionOpened
from aspicioqda.storage import migrations, schema


@contextmanager
def version_one() -> Iterator[None]:
    """Name schema version 1 as the current one (to build a genuine v1 project); always restored."""
    previous = schema.CURRENT_SCHEMA_VERSION
    vars(schema)["CURRENT_SCHEMA_VERSION"] = 1
    try:
        yield
    finally:
        vars(schema)["CURRENT_SCHEMA_VERSION"] = previous


class Timers:
    """Wraps real functions with a timer for the duration of one measured call (restored afterwards)."""

    def __init__(self) -> None:
        self.ms: dict[str, float] = {}
        self._undo: list[Callable[[], None]] = []

    def wrap(self, owner: Any, name: str, label: str) -> None:
        real = getattr(owner, name)

        def timed(*args: Any, **kwargs: Any) -> Any:
            started = time.perf_counter()
            try:
                return real(*args, **kwargs)
            finally:
                self.ms[label] = self.ms.get(label, 0.0) + (time.perf_counter() - started) * 1000.0

        setattr(owner, name, timed)
        self._undo.append(lambda: setattr(owner, name, real))

    def restore(self) -> None:
        for undo in reversed(self._undo):
            undo()
        self._undo.clear()


def median(values: list[float]) -> float:
    return round(statistics.median(values), 2)


def one_run(template: Path, scratch: Path, index: int) -> dict[str, float]:
    copied = lp.copy_closed_project(template, scratch / f"run{index}")
    out: dict[str, float] = {"project_mib": copied.stat().st_size / 1024**2}
    started = time.perf_counter()
    offer = ProjectSession.assess_migration(copied)
    out["assess_ms"] = (time.perf_counter() - started) * 1000.0
    if not isinstance(offer, MigrationOffer) or (offer.from_version, offer.to_version) != (1, 2):
        raise SystemExit(f"the copy cannot be migrated: {offer}")
    timers = Timers()
    timers.wrap(migrations, "_open_for_migration", "engine: open and validate the source")
    timers.wrap(migrations, "_take_pre_migration_backup", "engine: verified migration backup (v1)")
    timers.wrap(migrations, "_check_source", "engine: application check of the source (check_full_v1)")
    timers.wrap(migrations, "_apply_step", "engine: migration step (one transaction)")
    timers.wrap(session_module, "open_project", "session: open the migrated project")
    timers.wrap(ProjectSession, "_verify_migrated", "session: post-commit full check (check_full_v2)")
    timers.wrap(ProjectSession, "_protect_on_open", "session: protective on-open backup (v2)")
    try:
        started = time.perf_counter()
        result = ProjectSession.migrate_and_open(copied)
        out["total_migrate_and_open_ms"] = (time.perf_counter() - started) * 1000.0
    finally:
        timers.restore()
    if not isinstance(result, SessionOpened) or result.migration is None:
        raise SystemExit(f"the migration did not complete: {result}")
    result.session.close()
    out.update({f"{label}|ms": ms for label, ms in timers.ms.items()})
    return out


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scratch", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args(argv)
    if args.runs < 3:
        raise SystemExit("--runs must be at least 3")
    scratch = Path(args.scratch).resolve()
    repo = Path(__file__).resolve().parents[1]
    if repo in scratch.parents or scratch == repo:
        raise SystemExit("--scratch must be outside the repository")
    if scratch.exists() and any(scratch.iterdir()):
        raise SystemExit(f"--scratch must be a new or empty folder: {scratch}")
    scratch.mkdir(parents=True, exist_ok=True)
    print("building the large schema-v1 project (setup, not measured) ...", flush=True)
    with version_one():
        project = lp.build_large_project(scratch / "plantilla" / "grande.aspicio", scratch / "fuentes")
    runs = []
    for index in range(1, args.runs + 1):
        print(f"run {index} of {args.runs} ...", flush=True)
        runs.append(one_run(project.path, scratch, index))
    metrics = []
    for key in sorted({key for run in runs for key in run}):
        values = [run[key] for run in runs if key in run]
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
        "tool": "tools/migration_benchmark.py (Stage A7.2c)",
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "python": sys.version.split()[0],
        "os": platform.platform(),
        "corpus": {"main_sha256": lc.PINNED["main"]["sha256"], "paragraph_sha256": lc.PINNED["paragraph"]["sha256"]},
        "codings": project.coding_count,
        "template_project_mib": round(project.file_bytes / 1024**2, 2),
        "runs": args.runs,
        "metrics": metrics,
        "method": (
            "fresh copy of the closed v1 project per run, which migrate_and_open then migrates, verifies and opens; "
            "components are timed inside the total by wrapping the real functions; wall clock in this process; "
            "no thresholds"
        ),
    }
    Path(args.out).write_bytes((json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    print(f"report written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
