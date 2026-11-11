r"""Stage A9.2d window-geometry measurements of the retrieval-filter workflow. Native Windows; synthetic data only.

    python -I tools\gui_geometry_a92d.py --scratch <new or empty folder outside the repository> --out <report.json>
        [--repeats 3]

For each of the window sizes 1024 x 576, 1100 x 520 and 1280 x 720 (the actual size is read back, never assumed) and for
each of three *arms*, a fresh ``MainWindow`` on a fresh copy of one synthetic project performs the same steps (open,
select the parent code, include the subcodes, then a rename of a group, a membership change, a value change and the
deletion of that group, and, where the arm has a retrieval filter, the application of the filter through the real
dialog and its clearing):

* ``control``:      no retrieval filter at all; the message banner shows its natural text.
* ``filtered``:     the retrieval filter is active and follows every change (the A9.2c2 synchronization).
* ``same-banner``:  no retrieval filter, but after each step the banner is given exactly the text the ``filtered`` arm
                    showed, so a difference that is only the length of a message cannot be mistaken for the filter.

After every step it records, **with the banner still visible** and again **after clearing it**: the window size, its
minimum-size hint and preferred size, the splitter sizes, the text viewport width, the navigator and right-column hints,
the banner's own size, and how many times the window's width changed during the step. The retrieval-filter dialog's
minimum hint and initial size are recorded when it is shown. Each (size, arm) is repeated ``--repeats`` times in fresh
windows, so a result that is not reproducible is reported as such. Measurements and classification only; nothing is
asserted about thresholds and nothing is fixed here (the pre-existing G1 behaviour is not touched).

Classification of a change of a metric at one step (a change is relative to the previous step of the same arm):

* **A** existing behaviour: the control (natural text) changes the same way, or the same-banner arm does;
* **B** additional growth caused by the retrieval filter: neither control explains it, and it is the same in
  every repeat;
* **C** cannot be attributed: the arm's own repeats disagree.

Stage A9.2e adds (the arms above are unchanged, so the two stages are compared with the same tool):

* ``--shots <folder>``: native screenshots of the *states* (below), with the banner shown and cleared;
* the **states** section of the report: in one fresh window per size, the retrieval panel in seven states (unfiltered
  with the subcodes off and on; filtered with them on and off; a filter without results; a failed filtered retrieval;
  the filter cleared again), each measured with a realistic banner visible and after clearing it: right-column width,
  heading row, counts text as stored and as painted, the number of count lines, the list's height and hints, preferred
  sizes, splitters, viewport;
* ``--states-only``: skip the three arms (a few seconds instead of minutes).
"""

import argparse
import json
import shutil
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gui_smoke_a92d as smoke  # type: ignore[import-not-found]
from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QSplitter

from aspicioqda.domain.attribute_values import AttributeType  # noqa: F401  (kept for readers of the steps)
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.retrieval_filter import RetrievalFilter
from aspicioqda.ui import messages
from aspicioqda.ui.filter_dialog import ElidedLabel
from aspicioqda.ui.main_window import MainWindow

SIZES: list[tuple[int, int] | None] = [(1024, 576), (1100, 520), (1280, 720), None]  # None: the default size
ARMS = ("control", "filtered", "same-banner")


class WidthSpy(QObject):
    """Counts the changes of the window's width (a resize that moves the width) since the last reset."""

    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.window = window
        self.changes = 0

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self.window and event.type() == QEvent.Type.Resize:
            old, new = event.oldSize().width(), event.size().width()  # type: ignore[attr-defined]
            if old > 0 and old != new:
                self.changes += 1
        return False


def counts_facts(window: MainWindow) -> dict[str, Any]:
    """The counts text as stored, as painted and how many lines it takes (a wrapping label: the lines its text needs
    at its width; a one-line elided label: one). It works for both presentations, so two stages compare directly."""
    label = window.coded_counts
    shown = getattr(label, "shown_text", None)
    if callable(shown) and bool(getattr(label, "_abridged", None)):  # the one-line presentation (Stage A9.2e)
        painted, lines = str(shown()), 1
    else:
        metrics = label.fontMetrics()
        painted = label.text()
        box = metrics.boundingRect(QRect(0, 0, max(label.width(), 1), 0), int(Qt.TextFlag.TextWordWrap), painted)
        lines = max(1, round(box.height() / metrics.lineSpacing())) if painted else 0
    return {
        "text": label.text(),
        "painted": painted,
        "lines": lines,
        "height": label.height(),
        "accessible_name": label.accessibleName(),
        "accessible_description": label.accessibleDescription(),
        "tooltip": label.toolTip(),
        "list_accessible_description": window.coded_quotations.accessibleDescription(),
    }


def measure(window: MainWindow, spy: WidthSpy) -> dict[str, Any]:
    central = window.centralWidget()
    assert central is not None
    outer, inner = central.findChildren(QSplitter)[0], central.findChildren(QSplitter)[1]
    left = window.documents.parentWidget()
    right = window.coded_quotations.parentWidget()
    assert left is not None and right is not None
    row = window.retrieval_filter_summary.parentWidget()
    assert row is not None and row.layout() is not None
    heading = row.layout().itemAt(0).widget()  # type: ignore[union-attr]
    assert isinstance(heading, ElidedLabel)
    screen = window.screen()
    return {
        "screen": [screen.name(), screen.availableGeometry().width(), screen.availableGeometry().height()],
        "right_column_width": right.width(),
        "heading_row": [row.width(), row.height()],
        "heading_title_size": [heading.width(), heading.height()],
        "heading_button_size": [window.retrieval_filter_button.width(), window.retrieval_filter_button.height()],
        "counts": counts_facts(window),
        "counts_hints": {
            "minimum": [window.coded_counts.minimumSizeHint().width(), window.coded_counts.minimumSizeHint().height()],
            "preferred": [window.coded_counts.sizeHint().width(), window.coded_counts.sizeHint().height()],
            "height_for_width": window.coded_counts.heightForWidth(window.coded_counts.width())
            if window.coded_counts.hasHeightForWidth()
            else None,
        },
        "quotation_list_hints": [
            window.coded_quotations.minimumSizeHint().height(),
            window.coded_quotations.sizeHint().height(),
        ],
        "window": [window.width(), window.height()],
        "window_min_hint": [window.minimumSizeHint().width(), window.minimumSizeHint().height()],
        "window_preferred": [window.sizeHint().width(), window.sizeHint().height()],
        "central_min_hint": [central.minimumSizeHint().width(), central.minimumSizeHint().height()],
        "outer_splitter": list(outer.sizes()),
        "inner_splitter": list(inner.sizes()),
        "text_viewport_width": window.text_view.viewport().width(),
        "navigator_min_hint": [left.minimumSizeHint().width(), left.minimumSizeHint().height()],
        "navigator_preferred_width": left.sizeHint().width(),
        "right_column_min_hint": [right.minimumSizeHint().width(), right.minimumSizeHint().height()],
        "right_column_preferred_width": right.sizeHint().width(),
        "right_column_preferred_height": right.sizeHint().height(),
        "counts_label": [window.coded_counts.width(), window.coded_counts.height()],
        "quotation_list": [window.coded_quotations.width(), window.coded_quotations.height()],
        "heading": {
            "title_shown": heading.shown_text(),
            "title_full": heading.text(),
            "summary_shown": window.retrieval_filter_summary.shown_text(),
            "summary_full": window.retrieval_filter_summary.text(),
            "summary_width": window.retrieval_filter_summary.width(),
            "title_width": heading.width(),
        },
        "banner": {
            "visible": window.banner.isVisible(),
            "text_length": len(window.banner.text()),
            "size": [window.banner.width(), window.banner.height()],
            "min_hint": [window.banner.minimumSizeHint().width(), window.banner.minimumSizeHint().height()],
        },
        "width_changes_during_step": spy.changes,
    }


def fresh_window(
    app: QApplication, template: Path, folder: Path, size: tuple[int, int] | None
) -> tuple[MainWindow, Any, WidthSpy]:
    """A new window on a fresh copy of the template project (nothing opened yet), at ``size`` (None: the default)."""
    project = folder / "estudio.aspicio"
    folder.mkdir(parents=True)
    shutil.copy2(template, project)
    prompts = smoke.Prompts(app, None)
    prompts.path = project
    window = MainWindow(prompts=prompts)
    spy = WidthSpy(window)
    window.installEventFilter(spy)
    primary = QGuiApplication.primaryScreen()  # never left to Windows: on a second, smaller monitor a window is clamped
    window.move(primary.availableGeometry().topLeft())
    if size is not None:
        window.resize(*size)
    window.show()
    app.processEvents()
    return window, prompts, spy


def one_run(
    app: QApplication,
    template: Path,
    world: Any,
    folder: Path,
    size: tuple[int, int] | None,
    arm: str,
    banners: list[str] | None,
) -> dict[str, Any]:
    window, prompts, spy = fresh_window(app, template, folder, size)
    steps: list[dict[str, Any]] = []
    texts: list[str] = []
    dialog: dict[str, Any] = {}

    def settle() -> None:
        smoke.wait_until(app, lambda: window.idle)

    def record(name: str) -> None:
        if arm == "same-banner" and banners is not None and banners[len(steps)]:
            window._show("info", banners[len(steps)])  # exactly the text the filtered arm showed at this step
            app.processEvents()
        texts.append(window.banner.text())
        with_banner = measure(window, spy)
        window._show("none", "")
        app.processEvents()
        steps.append({"step": name, "with_banner": with_banner, "banner_cleared": measure(window, spy)})
        spy.changes = 0

    def select_group(name: str) -> None:
        for row in range(window.groups.count()):
            if window.groups.item(row).data(smoke.ID_ROLE) == world.groups[name]:
                window.groups.setCurrentRow(row)
                return
        raise AssertionError("group not listed")

    def select_document(index: int) -> None:
        for row in range(window.documents.count()):
            if window.documents.item(row).data(smoke.ID_ROLE) == world.docs[index]:
                window.documents.setCurrentRow(row)
        settle()
        smoke.wait_until(
            app, lambda: window._doc_attrs is not None and window._doc_attrs.document_id == world.docs[index]
        )

    def apply_filter() -> None:
        wanted = RetrievalFilter.of(
            documents=DocumentFilter.of(
                [world.groups["Sur"]],
                [AttributeCondition(world.attributes["Sector"], frozenset({smoke.EDUCACION}), False)],
            )
        )

        def step(modal: Any) -> None:
            dialog["minimum_hint"] = [modal.minimumSizeHint().width(), modal.minimumSizeHint().height()]
            dialog["initial_size"] = [modal.width(), modal.height()]
            dialog["size_hint"] = [modal.sizeHint().width(), modal.sizeHint().height()]
            dialog["tree_minimum"] = [modal.tree.minimumWidth(), modal.tree.minimumHeight()]
            for item, data in modal._choices():
                if (data[0] == "group" and data[1] in wanted.documents.group_ids) or (
                    data[0] == "value" and data[2] == smoke.EDUCACION
                ):
                    item.setCheckState(0, Qt.CheckState.Checked)
            smoke.press(modal, messages.FILTER_APPLY)

        prompts.retrieval_steps = [step]
        window.action_filter_retrieval.trigger()
        settle()
        smoke.wait_until(app, lambda: window._retrieval_filter_state != "pending")

    try:
        window.action_open.trigger()
        smoke.wait_until(app, lambda: window.documents.count() == 6 and window.idle)
        assert window.codes.select_code(world.codes["E"])
        settle()
        window.include_subcodes.setChecked(True)
        settle()
        record("opened")
        if arm == "filtered":
            apply_filter()
            assert not window._retrieval_filter.is_empty
        record("filter applied" if arm == "filtered" else "no-op (no filter)")
        select_group("Sur")
        prompts.group_forms = [("Zona sur", "")]
        window.action_edit_group.trigger()
        settle()
        record("rename group")
        select_group("Sur")  # by stable id: the name changed
        prompts.member_choices = [frozenset({2, 3})]
        prompts.confirmations = [True]
        window.action_group_members.trigger()
        settle()
        record("change membership")
        select_document(3)
        prompts.value_edits = [{world.attributes["Sector"]: None}]
        window.action_edit_document_attributes.trigger()
        settle()
        record("change a value")
        select_group("Sur")  # by stable id: the name changed
        prompts.confirmations = [True]
        window.action_delete_group.trigger()
        settle()
        record("delete the group")
        if arm == "filtered":
            if not window._retrieval_filter.is_empty:
                window.action_clear_retrieval_filter.trigger()
                settle()
            record("clear the filter")
        else:
            record("no-op (no filter, end)")
    finally:
        window.close()
        app.processEvents()
    return {"steps": steps, "banner_texts": texts, "dialog": dialog}


STATE_NAMES = (
    "unfiltered, subcodes off",
    "unfiltered, subcodes on",
    "filtered, subcodes on",
    "filtered, subcodes off",
    "filtered, no results",
    "filtered, failed retrieval",
    "filter cleared, subcodes on",
)


def state_matrix(
    app: QApplication,
    template: Path,
    world: Any,
    folder: Path,
    size: tuple[int, int] | None,
    shots: Path | None,
    key: str,
) -> list[dict[str, Any]]:
    """The panel in each of ``STATE_NAMES`` in one window, measured with a realistic banner visible and cleared."""
    import aspicioqda.ui.worker as worker_module  # the worker looks this name up at call time (a run-time seam)

    window, prompts, spy = fresh_window(app, template, folder, size)
    banner = messages.retrieval_filter_removed_text(["el grupo \u00abZona sur\u00bb"], emptied=False)
    states: list[dict[str, Any]] = []

    def settle() -> None:
        smoke.wait_until(app, lambda: window.idle)

    def choose(groups: set[str], values: set[str]) -> None:
        wanted_groups = {world.groups[name] for name in groups}

        def step(modal: Any) -> None:
            modal.clear_all()
            for item, data in modal._choices():
                if (data[0] == "group" and data[1] in wanted_groups) or (data[0] == "value" and data[2] in values):
                    item.setCheckState(0, Qt.CheckState.Checked)
            smoke.press(modal, messages.FILTER_APPLY)

        prompts.retrieval_steps = [step]
        window.action_filter_retrieval.trigger()
        settle()
        smoke.wait_until(app, lambda: window._retrieval_filter_state != "pending")

    def record(name: str) -> None:
        number = len(states) + 1
        window._show("info", banner)
        app.processEvents()
        with_banner = measure(window, spy)
        if shots is not None:
            window.grab().save(str(shots / f"{key}-{number:02d}-banner.png"))
        window._show("none", "")
        app.processEvents()
        cleared = measure(window, spy)
        if shots is not None:
            window.grab().save(str(shots / f"{key}-{number:02d}-clear.png"))
        states.append(
            {
                "state": name,
                "filter_state": window._retrieval_filter_state,
                "summary": window.retrieval_filter_summary.text(),
                "with_banner": with_banner,
                "banner_cleared": cleared,
            }
        )
        spy.changes = 0

    try:
        window.action_open.trigger()
        smoke.wait_until(app, lambda: window.documents.count() == 6 and window.idle)
        assert window.codes.select_code(world.codes["E"])
        settle()
        window.include_subcodes.setChecked(False)
        settle()
        record(STATE_NAMES[0])
        window.include_subcodes.setChecked(True)
        settle()
        record(STATE_NAMES[1])
        choose({"Sur"}, {smoke.EDUCACION})
        record(STATE_NAMES[2])
        window.include_subcodes.setChecked(False)
        settle()
        record(STATE_NAMES[3])
        window.include_subcodes.setChecked(True)
        settle()
        choose({"Vac\u00edo"}, set())
        record(STATE_NAMES[4])
        real = vars(worker_module)["retrieve_filtered"]

        def broken(*_a: Any, **_k: Any) -> Any:
            raise RuntimeError("synthetic failure")

        vars(worker_module)["retrieve_filtered"] = broken
        try:
            window.include_subcodes.setChecked(False)
            settle()
            record(STATE_NAMES[5])
        finally:
            vars(worker_module)["retrieve_filtered"] = real
        window.include_subcodes.setChecked(True)
        settle()
        window.action_clear_retrieval_filter.trigger()
        settle()
        record(STATE_NAMES[6])
        assert not prompts.failures, prompts.failures
    finally:
        window.close()
        app.processEvents()
    return states


def canonical_step_names(arm: str) -> list[str]:
    return [
        "opened",
        "filter applied" if arm == "filtered" else "no-op (no filter)",
        "rename group",
        "change membership",
        "change a value",
        "delete the group",
        "clear the filter" if arm == "filtered" else "no-op (no filter, end)",
    ]


METRICS: dict[str, Callable[[dict[str, Any]], Any]] = {
    "window width": lambda m: m["window"][0],
    "window height": lambda m: m["window"][1],
    "window min hint width": lambda m: m["window_min_hint"][0],
    "window min hint height": lambda m: m["window_min_hint"][1],
    "window preferred width": lambda m: m["window_preferred"][0],
    "window preferred height": lambda m: m["window_preferred"][1],
    "central min hint width": lambda m: m["central_min_hint"][0],
    "text viewport width": lambda m: m["text_viewport_width"],
    "navigator min hint width": lambda m: m["navigator_min_hint"][0],
    "right column min hint width": lambda m: m["right_column_min_hint"][0],
    "right column min hint height": lambda m: m["right_column_min_hint"][1],
    "right column preferred width": lambda m: m["right_column_preferred_width"],
    "right column preferred height": lambda m: m["right_column_preferred_height"],
    "outer splitter 0": lambda m: m["outer_splitter"][0],
    "outer splitter 1": lambda m: m["outer_splitter"][1],
    "inner splitter 0": lambda m: m["inner_splitter"][0],
    "inner splitter 1": lambda m: m["inner_splitter"][1],
    "inner splitter 2": lambda m: m["inner_splitter"][2],
    "counts label height": lambda m: m["counts_label"][1],
    "quotation list height": lambda m: m["quotation_list"][1],
    "quotation list width": lambda m: m["quotation_list"][0],
    "banner height": lambda m: m["banner"]["size"][1],
    "banner width": lambda m: m["banner"]["size"][0],
}


def classify(report: dict[str, Any]) -> dict[str, Any]:
    """The change since the previous step, per size, step, measurement point, metric and arm, and its class."""
    out: dict[str, Any] = {}
    for size_key, arms in report["measurements"].items():
        rows: list[dict[str, Any]] = []
        for point in ("with_banner", "banner_cleared"):
            for metric, get in METRICS.items():
                for position in range(1, 7):
                    changes: dict[str, list[int]] = {}
                    for arm in ARMS:
                        seen: list[int] = []
                        for repeat in arms[arm]:
                            steps = repeat["steps"]
                            seen.append(get(steps[position][point]) - get(steps[position - 1][point]))
                        changes[arm] = seen
                    unstable = {arm for arm, values in changes.items() if len(set(values)) > 1}
                    control, filtered, banner = (changes[a][0] for a in ARMS)
                    if "filtered" in unstable or "control" in unstable or "same-banner" in unstable:
                        klass = "C"
                    elif filtered == 0 and control == 0 and banner == 0:
                        continue
                    elif filtered in (control, banner):
                        klass = "A"
                    else:
                        klass = "B"
                    rows.append(
                        {
                            "point": point,
                            "metric": metric,
                            "step": canonical_step_names("filtered")[position],
                            "control": changes["control"],
                            "filtered": changes["filtered"],
                            "same-banner": changes["same-banner"],
                            "class": klass,
                        }
                    )
        out[size_key] = rows
    return out


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scratch", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument(
        "--allow-offscreen",
        action="store_true",
        help="also accept the offscreen platform (QT_QPA_PLATFORM=offscreen), only to compare it with the native one",
    )
    parser.add_argument("--shots", help="a folder for native screenshots of the states (Stage A9.2e)")
    parser.add_argument("--states-only", action="store_true", help="measure the states only, not the three arms")
    args = parser.parse_args(argv)
    scratch = Path(args.scratch).resolve()
    repository = Path(__file__).resolve().parents[1]
    if repository in scratch.parents or scratch == repository:
        raise SystemExit("--scratch must be outside the repository")
    if scratch.exists() and any(scratch.iterdir()):
        raise SystemExit(f"--scratch must be a new or empty folder: {scratch}")
    scratch.mkdir(parents=True, exist_ok=True)
    (scratch / "fuentes").mkdir()
    template = scratch / "plantilla" / "estudio.aspicio"
    template.parent.mkdir()
    world = smoke.build(template, scratch / "fuentes")
    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    if app.platformName() != "windows" and not (args.allow_offscreen and app.platformName() == "offscreen"):
        raise SystemExit(
            "this measurement runs on the native Windows Qt platform only (or offscreen with --allow-offscreen); "
            f"got {app.platformName()!r}"
        )
    shots = Path(args.shots).resolve() if args.shots else None
    if shots is not None:
        shots.mkdir(parents=True, exist_ok=True)
    measurements: dict[str, dict[str, list[dict[str, Any]]]] = {}
    dialogs: dict[str, Any] = {}
    states: dict[str, Any] = {}
    for size in SIZES:
        key = "default" if size is None else f"{size[0]}x{size[1]}"
        measurements[key] = {arm: [] for arm in ARMS}
        banners: list[str] | None = None
        for arm in () if args.states_only else ("control", "filtered", "same-banner"):  # same-banner needs filtered's
            for repeat in range(args.repeats):
                print(f"{key} {arm} run {repeat + 1}/{args.repeats} ...", flush=True)
                result = one_run(app, template, world, scratch / f"{key}-{arm}-{repeat}", size, arm, banners)
                measurements[key][arm].append(result)
                if arm == "filtered" and repeat == 0:
                    banners = list(result["banner_texts"])
                    dialogs[key] = result["dialog"]
                time.sleep(0.05)
        print(f"{key} states ...", flush=True)
        states[key] = state_matrix(app, template, world, scratch / f"{key}-states", size, shots, key)
    report: dict[str, Any] = {
        "tool": "tools/gui_geometry_a92d.py (Stage A9.2d; states and screenshots: Stage A9.2e)",
        "qt_platform": app.platformName(),
        "sizes": ["default" if size is None else f"{size[0]}x{size[1]}" for size in SIZES],
        "repeats": args.repeats,
        "measurements": measurements,
        "retrieval_dialog": dialogs,
        "states": states,
    }
    if args.states_only:
        report["classification"] = {}
    else:
        report["classification"] = classify(report)
    Path(args.out).write_bytes((json.dumps(report, indent=1, sort_keys=True, ensure_ascii=True) + "\n").encode())
    totals = {"A": 0, "B": 0, "C": 0}
    for rows in report["classification"].values():
        for row in rows:
            totals[row["class"]] += 1
    print(f"classified changes: {totals}; report written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
