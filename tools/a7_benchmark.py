r"""Stage A7.5 integrated benchmark: measurements only, never a pass/fail timing gate.

    python -I tools\a7_benchmark.py --scratch <new or empty folder outside the repository> --out <report.json>

Builds the Stage 6a large synthetic project as a genuine **schema-v1** project (setup, not measured), then, in each of
``--runs`` (at least 3) comparable runs, works on a fresh copy of the closed file and reports two separate sections:

**Database / application timings** (no Qt): the whole ``migrate_and_open`` of the genuine v1 project (including its
verified backup and the full integrity checks), reopening the migrated v2 project (including its protective backup),
then, after a setup that is not timed (300 small documents, 40 groups of 60 members, 20 attributes with a value on every
document), group listing with members, the members of one group, attribute-definition listing, one document's
attributes, an add-only batch of 20 values (no backup), and the commands that take a verified backup first (an
overwrite batch, a group rename, an attribute rename, a group deletion).

**GUI timings** (Qt, the platform named in the report): the real ``MainWindow`` and worker on the populated copy:
opening the project until the window is idle with the groups and attributes panels filled, showing the short
document, the single-paragraph document and the 1.9 M code point document (each until displayed and idle, with its
attribute read), and navigating to a late coded quotation across documents.

Every number is wall-clock milliseconds in this process on this machine; the median, minimum and maximum over the runs
are reported. No thresholds are invented and no integrity check is relaxed.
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
from groups_benchmark import add_small_documents  # type: ignore[import-not-found]
from PySide6.QtWidgets import QApplication

from aspicioqda.app.attributes import (
    attribute_definitions,
    create_attribute,
    document_attributes,
    edit_attribute,
    set_document_attributes,
)
from aspicioqda.app.groups import (
    create_document_group,
    delete_document_group,
    document_groups,
    edit_document_group,
    set_group_members,
)
from aspicioqda.app.session import ProjectSession, SessionOpened, session_store
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.storage import repo, schema
from aspicioqda.ui.main_window import ID_ROLE, MainWindow, QtPrompts

KINDS = (AttributeType.TEXT, AttributeType.NUMBER, AttributeType.DATE, AttributeType.BOOLEAN)
SAMPLES = ("texto sintetico", "-12.5", "2026-11-07", "true")


@contextmanager
def version_one() -> Iterator[None]:
    """Name schema version 1 as the current one (to build a genuine v1 project); always restored."""
    previous = schema.CURRENT_SCHEMA_VERSION
    vars(schema)["CURRENT_SCHEMA_VERSION"] = 1
    try:
        yield
    finally:
        vars(schema)["CURRENT_SCHEMA_VERSION"] = previous


def ms(since: float) -> float:
    return (time.perf_counter() - since) * 1000.0


def opened(result: Any) -> ProjectSession:
    if not isinstance(result, SessionOpened):
        raise SystemExit(f"could not open the project: {result}")
    return result.session


def database_section(copied: Path, documents: int, groups: int, per_group: int, attributes: int) -> dict[str, float]:
    out: dict[str, float] = {}
    started = time.perf_counter()
    session = opened(ProjectSession.migrate_and_open(copied))
    out["db|migrate genuine v1 and open (backup, integrity, protective backup)"] = ms(started)
    session.close()
    started = time.perf_counter()
    session = opened(ProjectSession.open(copied))
    out["db|reopen the v2 project (includes its protective backup)"] = ms(started)
    try:
        ids = add_small_documents(session, documents)  # setup, not timed
        group_ids = [create_document_group(session, f"Grupo {n:03d}") for n in range(groups)]
        for n, group in enumerate(group_ids):
            members = [ids[(n * 7 + k) % len(ids)] for k in range(per_group)]
            set_group_members(session, group, expected_members=(), members=members)
        defined = [
            (create_attribute(session, f"Atributo {n:03d}", KINDS[n % 4]), KINDS[n % 4]) for n in range(attributes)
        ]
        for doc in ids[1:]:
            changes = {a: SAMPLES[KINDS.index(k)] for a, k in defined}
            set_document_attributes(session, doc, expected_values={}, changes=changes)
        out["groups"], out["memberships"] = float(groups), float(groups * per_group)
        out["definitions"], out["values"] = float(attributes), float(attributes * (len(ids) - 1))
        started = time.perf_counter()
        overview = document_groups(session)
        out["db|list groups with their members, first call"] = ms(started)
        later = []
        for _ in range(5):
            started = time.perf_counter()
            document_groups(session)
            later.append(ms(started))
        out["db|list groups with their members, repeated (median of 5)"] = statistics.median(later)
        store, _author = session_store(session)
        started = time.perf_counter()
        with store.read() as read:
            repo.list_group_member_ids(read, overview[0].group_id)
        out["db|the members of one group"] = ms(started)
        started = time.perf_counter()
        attribute_definitions(session)
        out["db|list attribute definitions with counts"] = ms(started)
        later = []
        for doc in ids[1:6]:
            started = time.perf_counter()
            document_attributes(session, doc)
            later.append(ms(started))
        out["db|read one document's attributes (median of 5)"] = statistics.median(later)
        started = time.perf_counter()
        set_document_attributes(
            session, ids[0], expected_values={}, changes={a: SAMPLES[KINDS.index(k)] for a, k in defined}
        )
        out["db|add-only batch of all attribute values to one document (no backup)"] = ms(started)
        current = document_attributes(session, ids[0]).stored
        started = time.perf_counter()
        set_document_attributes(session, ids[0], expected_values=current, changes={a: None for a, _k in defined})
        out["db|clear all attribute values of one document (verified backup first)"] = ms(started)
        target = overview[0]
        started = time.perf_counter()
        edit_document_group(session, target.group_id, expected=target, name="Grupo renombrado", description="x")
        out["db|rename a group (verified backup first)"] = ms(started)
        definition = attribute_definitions(session)[0]
        started = time.perf_counter()
        edit_attribute(
            session, definition.attribute_id, expected=definition, name="Atributo renombrado", description="x"
        )
        out["db|rename an attribute (verified backup first)"] = ms(started)
        victim = document_groups(session)[1]
        started = time.perf_counter()
        delete_document_group(session, victim.group_id, expected=victim)
        out["db|delete a group of 60 members (verified backup first)"] = ms(started)
    finally:
        session.close()
    return out


def pump(app: QApplication, predicate: Callable[[], bool], timeout: float = 300.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise SystemExit("a GUI step did not finish in time")
        app.processEvents()
        time.sleep(0.002)
    app.processEvents()


class OpenOnly(QtPrompts):
    def __init__(self) -> None:
        self.path: Path | None = None

    def open_project(self, parent: Any) -> Path | None:
        return self.path


def late_quotation(project: Any) -> tuple[str, str]:
    """The id of a short plain single-code quotation of the main document nearest to its end, and its code name."""
    corpus = lc.main_corpus()
    target = int(corpus.cp_length * 0.999)
    pool = [q for q in corpus.quotations if q.kind == "plain" and len(q.codes) == 1 and q.end - q.start <= 24]
    planned = min(pool, key=lambda q: abs(q.start - target))
    return str(project.main.quotation_ids[planned.index]), planned.codes[0]


def gui_section(app: QApplication, copied: Path, project: Any) -> dict[str, float]:
    out: dict[str, float] = {}
    prompts = OpenOnly()
    prompts.path = copied
    window = MainWindow(prompts=prompts)
    window.resize(1280, 720)
    window.show()
    app.processEvents()
    try:
        started = time.perf_counter()
        window.action_open.trigger()
        pump(app, lambda: window.idle and window.groups.count() > 0 and window.attributes.rowCount() > 0)
        out["gui|open the project until idle with the group and attribute panels filled"] = ms(started)
        before = (window.width(), window.text_view.viewport().width())

        def show(name: str, document_id: str) -> None:
            row = next(
                r for r in range(window.documents.count()) if window.documents.item(r).data(ID_ROLE) == document_id
            )
            started = time.perf_counter()
            window.documents.setCurrentRow(row)
            pump(
                app, lambda: window.idle and window._binding is not None and window._binding.document_id == document_id
            )
            out[f"gui|show the {name} document until displayed and idle (with its attributes)"] = ms(started)

        show("short", project.small.document_id)
        show("single-paragraph", project.paragraph.document_id)
        show("1.9 M code point", project.main.document_id)
        show("short", project.small.document_id)
        identifier, code = late_quotation(project)
        started = time.perf_counter()
        assert window.codes.select_code(project.code_ids[code])
        pump(
            app,
            lambda: (
                window.idle
                and identifier
                in {str(window.coded_quotations.item(r).data(ID_ROLE)) for r in range(window.coded_quotations.count())}
            ),
        )
        out["gui|select a code and list its coded quotations"] = ms(started)
        coded = window.coded_quotations
        coded.setCurrentRow(next(r for r in range(coded.count()) if coded.item(r).data(ID_ROLE) == identifier))
        started = time.perf_counter()
        window.go_to_coded_quotation()
        pump(
            app,
            lambda: (
                window.idle and window._binding is not None and window._binding.document_id == project.main.document_id
            ),
        )
        out["gui|navigate from the short document to a late coded quotation"] = ms(started)
        after = (window.width(), window.text_view.viewport().width())
        out["gui|window width changed during the session (pixels)"] = float(abs(after[0] - before[0]))
        out["gui|viewport width changed during the session (pixels)"] = float(abs(after[1] - before[1]))
    finally:
        window.close()
        app.processEvents()
    return out


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scratch", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--documents", type=int, default=300)
    parser.add_argument("--groups", type=int, default=40)
    parser.add_argument("--per-group", type=int, default=60)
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
    print("building the large genuine v1 project (setup, not measured) ...", flush=True)
    with version_one():
        project = lp.build_large_project(scratch / "plantilla" / "grande.aspicio", scratch / "fuentes")
    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    runs: list[dict[str, float]] = []
    for index in range(1, args.runs + 1):
        print(f"run {index} of {args.runs} ...", flush=True)
        copied = lp.copy_closed_project(project.path, scratch / f"run{index}")
        result = database_section(copied, args.documents, args.groups, args.per_group, args.attributes)
        result.update(gui_section(app, copied, project))
        runs.append(result)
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
        "tool": "tools/a7_benchmark.py (Stage A7.5)",
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "python": sys.version.split()[0],
        "os": platform.platform(),
        "qt_platform": app.platformName(),
        "corpus": {"main_sha256": lc.PINNED["main"]["sha256"], "paragraph_sha256": lc.PINNED["paragraph"]["sha256"]},
        "template_project_mib": round(project.file_bytes / 1024**2, 2),
        "setup": {
            "small_documents": args.documents,
            "groups": args.groups,
            "members_per_group": args.per_group,
            "attributes": args.attributes,
        },
        "runs": args.runs,
        "metrics": metrics,
        "method": (
            "fresh copy of the closed genuine v1 project per run; 'db|' rows are application and storage calls in "
            "this process, 'gui|' rows the real window and worker on the platform named above; wall clock; commands "
            "that take a verified backup include it; no thresholds"
        ),
    }
    Path(args.out).write_bytes((json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    print(f"report written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
