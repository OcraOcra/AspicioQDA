r"""Stage A7.5 window-geometry probe: records every change of the main window's width, with step and Python stack.

    python -I tools\gui_geometry_probe.py --scratch <new or empty folder outside the repository> --out <report.json>
        [--runs 8] [--small-documents 300] [--no-a7]

Builds the Stage 6a large synthetic project (setup), optionally adds small documents and, unless ``--no-a7``, ten groups
and thirty attributes with values (A7 content; the imports are lazy so the probe also runs on a commit before A7 with
``--no-a7``). Then, ``--runs`` times, it opens a fresh ``MainWindow`` (1280 x 720, on whatever Qt platform the process
uses: native Windows when run directly) on a copy of the closed project and performs the benchmark's GUI steps: open,
show the three documents, list the coded quotations of a code, navigate to a late quotation. An event filter records
every ``Resize`` of the window that changes its width, with the step it happened in, the window's minimum width, the
busy indicator's text and the innermost Python frames, so a rare resize can be reproduced and explained (A7.5, Part 5).
Measurements and traces only; it never changes a project it did not copy.
"""

import argparse
import json
import sys
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import large_project as lp  # type: ignore[import-not-found]
from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication

from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.ui.main_window import ID_ROLE, MainWindow, QtPrompts


class OpenOnly(QtPrompts):
    def __init__(self) -> None:
        self.path: Path | None = None

    def open_project(self, parent: Any) -> Path | None:
        return self.path


def pump(app: QApplication, predicate: Callable[[], bool], timeout: float = 300.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise SystemExit("a step did not finish in time")
        app.processEvents()
        time.sleep(0.002)
    app.processEvents()


class Spy(QObject):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.window = window
        self.step = "start"
        self.events: list[dict[str, Any]] = []

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self.window and event.type() == QEvent.Type.Resize:
            old, new = event.oldSize().width(), event.size().width()  # type: ignore[attr-defined]
            if old > 0 and old != new:
                frames = [f"{f.name}:{f.lineno}" for f in traceback.extract_stack()[-8:-1]]
                self.events.append(
                    {
                        "step": self.step,
                        "old_width": old,
                        "new_width": new,
                        "minimum_width": self.window.minimumWidth(),
                        "busy_indicator": self.window.busy_indicator.text(),
                        "frames": list(reversed(frames)),
                    }
                )
        return False


def populate(path: Path, small_documents: int, a7: bool) -> None:
    opened = ProjectSession.open(path)
    assert isinstance(opened, SessionOpened)
    session = opened.session
    try:
        from groups_benchmark import add_small_documents  # type: ignore[import-not-found]

        add_small_documents(session, small_documents)
        if a7:
            from aspicioqda.app.attributes import create_attribute, set_document_attributes
            from aspicioqda.app.groups import create_document_group, set_group_members
            from aspicioqda.app.queries import list_documents
            from aspicioqda.domain.attribute_values import AttributeType

            documents = [d.document_id for d in list_documents(session)]
            kinds = (AttributeType.TEXT, AttributeType.NUMBER, AttributeType.DATE, AttributeType.BOOLEAN)
            samples = ("valor de muestra", "-12.5", "2026-11-07", "true")
            attributes = [create_attribute(session, f"Atributo {n:02d}", kinds[n % 4]) for n in range(30)]
            for n in range(10):
                group = create_document_group(session, f"Grupo {n:02d}")
                set_group_members(session, group, expected_members=(), members=documents[: 3 + n])
            for doc in documents[:5]:
                changes = {a: samples[i % 4] for i, a in enumerate(attributes)}
                set_document_attributes(session, doc, expected_values={}, changes=changes)
    finally:
        session.close()


def one_run(app: QApplication, copied: Path, project: Any) -> dict[str, Any]:
    prompts = OpenOnly()
    prompts.path = copied
    window = MainWindow(prompts=prompts)
    spy = Spy(window)
    window.installEventFilter(spy)
    window.resize(1280, 720)
    window.show()
    app.processEvents()
    widths: dict[str, int] = {}
    try:
        spy.step = "open"
        window.action_open.trigger()
        pump(app, lambda: window.idle and window.documents.count() > 0)
        widths["after open"] = window.width()

        def show(tag: str, document_id: str) -> None:
            spy.step = f"show {tag}"
            row = next(
                r for r in range(window.documents.count()) if window.documents.item(r).data(ID_ROLE) == document_id
            )
            window.documents.setCurrentRow(row)
            pump(
                app, lambda: window.idle and window._binding is not None and window._binding.document_id == document_id
            )
            widths[f"after show {tag}"] = window.width()

        show("short", project.small.document_id)
        show("single-paragraph", project.paragraph.document_id)
        show("1.9 M", project.main.document_id)
        show("short again", project.small.document_id)
        spy.step = "list coded quotations"
        code_name = next(iter(project.code_ids))
        assert window.codes.select_code(project.code_ids[code_name])
        pump(app, lambda: window.idle and window.coded_quotations.count() > 0)
        widths["after listing"] = window.width()
        spy.step = "navigate"
        window.coded_quotations.setCurrentRow(0)
        window.go_to_coded_quotation()
        pump(app, lambda: window.idle and window._binding is not None)
        widths["after navigation"] = window.width()
        spy.step = "end"
    finally:
        window.close()
        app.processEvents()
    return {"widths": widths, "events": spy.events}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scratch", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--runs", type=int, default=8)
    parser.add_argument("--small-documents", type=int, default=300)
    parser.add_argument("--no-a7", action="store_true")
    args = parser.parse_args(argv)
    scratch = Path(args.scratch).resolve()
    repository = Path(__file__).resolve().parents[1]
    if repository in scratch.parents or scratch == repository:
        raise SystemExit("--scratch must be outside the repository")
    if scratch.exists() and any(scratch.iterdir()):
        raise SystemExit(f"--scratch must be a new or empty folder: {scratch}")
    scratch.mkdir(parents=True, exist_ok=True)
    print("building the large project (setup) ...", flush=True)
    project = lp.build_large_project(scratch / "plantilla" / "grande.aspicio", scratch / "fuentes")
    template = scratch / "poblada" / "grande.aspicio"
    template.parent.mkdir()
    template.write_bytes(project.path.read_bytes())
    populate(template, args.small_documents, not args.no_a7)
    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    runs = []
    for index in range(1, args.runs + 1):
        print(f"run {index} of {args.runs} ...", flush=True)
        copied = lp.copy_closed_project(template, scratch / f"run{index}")
        runs.append(one_run(app, copied, project))
    changed = [r for r in runs if r["events"]]
    report = {
        "tool": "tools/gui_geometry_probe.py (Stage A7.5)",
        "qt_platform": app.platformName(),
        "a7_content": not args.no_a7,
        "small_documents": args.small_documents,
        "runs": args.runs,
        "runs_with_a_width_change": len(changed),
        "detail": runs,
    }
    Path(args.out).write_bytes((json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    print(f"{len(changed)} of {args.runs} runs changed the window width; report written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
