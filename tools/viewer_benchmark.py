r"""Stage 6a viewer benchmark: measurements only, never a pass/fail timing gate.

    .venv\Scripts\python.exe -I tools\viewer_benchmark.py --scratch <new or empty folder> --out <report.json>

Runs the real ``MainWindow`` (native Windows Qt rendering, a visible window; refuses the offscreen platform) on the
synthetic large project built by ``tools/large_project.py`` and writes a JSON report in the shape of
``docs/roadmap/M0_SPIKES.md`` section 5 (metrics with median and runs). Every number is wall-clock time or process
memory measured on this machine; anything that cannot be measured reliably is listed under ``not_measured`` instead of
being estimated. Nothing in ``src/`` is changed or instrumented: timings come from test-only wrappers installed around
existing functions inside this process.

Method notes (also written into the report):

* ``--runs`` comparable runs (default 5), each on a fresh copy of the closed project and a fresh window. Run 1 is the
  *cold* run for this process (fonts, Qt and Python caches empty); the median over all runs is reported next to it.
* The setup cost (building the project) is measured separately and is not part of any viewer metric.
* "worker" metrics are measured on the session-owning thread (wrappers around ``ProjectSession.open``,
  ``current_revision_text`` and ``quotations_by_document``); "GUI" metrics are measured on the GUI thread.
* The longest GUI-thread stall is the largest gap between two ticks of a 5 ms timer minus 5 ms, while a phase runs.
* Memory is the process working set and private bytes from ``GetProcessMemoryInfo`` (after ``gc.collect()``); Python
  heap figures come from one separate ``tracemalloc`` pass because tracing slows everything down.
* Scrolling is simulated by moving the scroll bar and forcing a full viewport paint (``viewport().grab()``) per step,
  with and without the 5,000 highlights; this measures paint cost, not what a person perceives.
"""

import argparse
import ctypes
import gc
import itertools
import json
import platform
import statistics
import sys
import time
import tracemalloc
import winreg
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import large_corpus as lc  # type: ignore[import-not-found]
import large_project as lp  # type: ignore[import-not-found]
from PySide6 import __version__ as pyside_version
from PySide6.QtCore import QTimer, qVersion
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from aspicioqda.app import queries
from aspicioqda.app.session import ProjectSession
from aspicioqda.ui import worker as worker_module
from aspicioqda.ui.main_window import ID_ROLE, MainWindow, QtPrompts
from aspicioqda.ui.text_bridge import DisplayedDocument, expected_raw_text

HEARTBEAT_MS = 5
LONG_WAIT = 600.0


# --- measurement plumbing --------------------------------------------------------------------------


class Counters(ctypes.Structure):
    _fields_ = (
        ("cb", ctypes.c_ulong),
        ("PageFaultCount", ctypes.c_ulong),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    )


class MemoryStatus(ctypes.Structure):
    _fields_ = (
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
    )


def process_memory_mb() -> tuple[float, float]:
    """(working set, private bytes) of this process in MiB, after a garbage collection."""
    gc.collect()
    psapi: Any = ctypes.WinDLL("psapi")
    kernel: Any = ctypes.WinDLL("kernel32")
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    counters = Counters()
    counters.cb = ctypes.sizeof(Counters)
    psapi.GetProcessMemoryInfo.argtypes = (ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_ulong)
    if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        raise OSError("GetProcessMemoryInfo failed")
    mib = 1024.0 * 1024.0
    return counters.WorkingSetSize / mib, counters.PrivateUsage / mib


def machine_description() -> dict[str, Any]:
    kernel: Any = ctypes.WinDLL("kernel32")
    status = MemoryStatus()
    status.dwLength = ctypes.sizeof(MemoryStatus)
    kernel.GlobalMemoryStatusEx(ctypes.byref(status))
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        cpu = str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
    screen = QGuiApplication.primaryScreen()
    return {
        "os": platform.platform(),
        "cpu": cpu,
        "logical_cpus": __import__("os").cpu_count(),
        "ram_gb": round(status.ullTotalPhys / 1024**3, 1),
        "qpa_platform": QGuiApplication.platformName(),
        "screen": {
            "size": [screen.size().width(), screen.size().height()],
            "device_pixel_ratio": screen.devicePixelRatio(),
            "logical_dpi": screen.logicalDotsPerInch(),
        },
    }


class Recorder:
    """Named lists of measurements for the run in progress."""

    def __init__(self) -> None:
        self.values: dict[str, list[float]] = {}

    def add(self, name: str, value: float) -> None:
        self.values.setdefault(name, []).append(value)

    def take(self, name: str) -> list[float]:
        return self.values.pop(name, [])


class Heartbeat:
    """A 5 ms timer on the GUI thread; the largest gap between ticks is the longest stall in that interval."""

    def __init__(self) -> None:
        self.ticks: list[float] = []
        self.timer = QTimer()
        self.timer.setInterval(HEARTBEAT_MS)
        self.timer.timeout.connect(lambda: self.ticks.append(time.perf_counter()))
        self.timer.start()

    def mark(self) -> int:
        self.ticks.append(time.perf_counter())
        return len(self.ticks) - 1

    def longest_stall_ms(self, since: int) -> float:
        window = [*self.ticks[since:], time.perf_counter()]
        gaps = [(b - a) * 1000.0 - HEARTBEAT_MS for a, b in itertools.pairwise(window)]
        return max(0.0, max(gaps, default=0.0))


def pump(app: QApplication, predicate: Callable[[], bool]) -> None:
    deadline = time.monotonic() + LONG_WAIT
    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError("condition not reached in time")
        app.processEvents()
        time.sleep(0.001)
    app.processEvents()


class PathPrompts(QtPrompts):
    def __init__(self, path: Path) -> None:
        self.path = path

    def open_project(self, parent: Any) -> Path | None:
        return self.path


def install_wrappers(rec: Recorder) -> None:
    """Test-only timing wrappers around existing functions (nothing in src/ is edited)."""

    def timed(name: str, function: Callable[..., Any]) -> Callable[..., Any]:
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            started = time.perf_counter()
            try:
                return function(*args, **kwargs)
            finally:
                rec.add(name, (time.perf_counter() - started) * 1000.0)

        return wrapper

    original_open = ProjectSession.open.__func__  # type: ignore[attr-defined]
    type.__setattr__(ProjectSession, "open", classmethod(timed("worker.session_open_ms", original_open)))
    namespace = vars(worker_module)
    namespace["current_revision_text"] = timed("worker.read_revision_ms", queries.current_revision_text)
    namespace["quotations_by_document"] = timed("worker.read_quotations_ms", queries.quotations_by_document)
    original_show = DisplayedDocument.show.__func__  # type: ignore[attr-defined]
    type.__setattr__(DisplayedDocument, "show", classmethod(timed("gui.display_total_ms", original_show)))


def instrument_window(window: MainWindow, rec: Recorder) -> None:
    def timed_method(name: str, method: Callable[..., Any]) -> Callable[..., Any]:
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            started = time.perf_counter()
            try:
                return method(*args, **kwargs)
            finally:
                rec.add(name, (time.perf_counter() - started) * 1000.0)

        return wrapper

    window._render_highlights = timed_method("gui.highlight_build_ms", window._render_highlights)  # type: ignore[method-assign]
    window._fill_document_quotations = timed_method(  # type: ignore[method-assign]
        "gui.quotation_list_fill_incl_highlights_ms", window._fill_document_quotations
    )
    window._document_loaded = timed_method("gui.document_loaded_handler_ms", window._document_loaded)  # type: ignore[method-assign]


def select_row(window: MainWindow, row: int) -> None:
    window.document_quotations.setCurrentRow(row)


def median(values: list[float]) -> float:
    return round(statistics.median(values), 3)


# --- the phases of one run -------------------------------------------------------------------------


def isolated_costs(lc_corpus: Any, revision: Any) -> dict[str, float]:
    """The pieces of ``DisplayedDocument.show`` timed on a fresh visible widget: setPlainText, the fidelity check and
    the position map. (In-situ totals come from the wrapper around ``DisplayedDocument.show``.)"""
    from PySide6.QtWidgets import QPlainTextEdit

    from aspicioqda.domain.ids import RevisionId
    from aspicioqda.text.positions import PositionMap

    view = QPlainTextEdit()
    view.resize(1400, 700)
    view.show()
    started = time.perf_counter()
    view.setPlainText(lc_corpus.text)
    set_ms = (time.perf_counter() - started) * 1000.0
    started = time.perf_counter()
    same = view.document().toRawText() == expected_raw_text(lc_corpus.text)
    check_ms = (time.perf_counter() - started) * 1000.0
    started = time.perf_counter()
    PositionMap(lc_corpus.text, RevisionId(revision))
    map_ms = (time.perf_counter() - started) * 1000.0
    view.close()
    assert same
    return {"set_plain_text_ms": set_ms, "fidelity_check_ms": check_ms, "position_map_ms": map_ms}


def scroll_costs(window: MainWindow, app: QApplication, frames: int = 60) -> list[float]:
    """Per-frame cost of a forced full viewport paint while stepping the scroll bar from top to bottom."""
    bar = window.text_view.verticalScrollBar()
    bar.setValue(bar.minimum())
    app.processEvents()
    costs = []
    span = max(1, bar.maximum() - bar.minimum())
    for step in range(frames):
        bar.setValue(bar.minimum() + span * step // (frames - 1))
        app.processEvents()
        started = time.perf_counter()
        window.text_view.viewport().grab()
        costs.append((time.perf_counter() - started) * 1000.0)
    return costs


def one_run(
    index: int, template: Path, scratch: Path, app: QApplication, heart: Heartbeat, rec: Recorder, project: Any
) -> dict[str, float]:
    out: dict[str, float] = {}
    copied = lp.copy_closed_project(template, scratch / f"run{index}")
    window = MainWindow(prompts=PathPrompts(copied))
    window.resize(1400, 800)
    window.show()
    app.processEvents()
    instrument_window(window, rec)
    view = window.text_view
    out["memory.baseline_private_mb"] = process_memory_mb()[1]

    mark, started = heart.mark(), time.perf_counter()  # --- open the project
    window.action_open.trigger()
    pump(app, lambda: window.idle)
    out["open.total_ms"] = (time.perf_counter() - started) * 1000.0
    out["open.gui_longest_stall_ms"] = heart.longest_stall_ms(mark)
    out["open.worker_session_open_ms"] = sum(rec.take("worker.session_open_ms"))
    rec.values.clear()
    out["memory.after_open_private_mb"] = process_memory_mb()[1]

    main_row = next(
        r for r in range(window.documents.count()) if window.documents.item(r).data(ID_ROLE) == project.main.document_id
    )
    mark, started = heart.mark(), time.perf_counter()  # --- load the large document
    window.documents.setCurrentRow(main_row)
    pump(
        app,
        lambda: window.idle and window._binding is not None and window._binding.document_id == project.main.document_id,
    )
    out["main.load_total_ms"] = (time.perf_counter() - started) * 1000.0
    out["main.load_gui_longest_stall_ms"] = heart.longest_stall_ms(mark)
    out["main.worker_read_revision_ms"] = sum(rec.take("worker.read_revision_ms"))
    out["main.worker_read_quotations_ms"] = sum(rec.take("worker.read_quotations_ms"))
    out["main.gui_display_total_ms"] = sum(rec.take("gui.display_total_ms"))  # setPlainText + fidelity + PositionMap
    out["main.gui_quotation_list_fill_incl_highlights_ms"] = sum(rec.take("gui.quotation_list_fill_incl_highlights_ms"))
    out["main.gui_highlight_build_ms"] = sum(rec.take("gui.highlight_build_ms"))
    out["main.gui_document_loaded_handler_ms"] = sum(rec.take("gui.document_loaded_handler_ms"))
    started = time.perf_counter()
    mark = heart.mark()
    view.viewport().grab()
    out["main.first_full_paint_ms"] = (time.perf_counter() - started) * 1000.0
    out["main.first_paint_longest_stall_ms"] = heart.longest_stall_ms(mark)
    out["memory.after_main_loaded_private_mb"] = process_memory_mb()[1]
    out["memory.after_main_loaded_working_set_mb"] = process_memory_mb()[0]

    selection_costs, rebuild_costs = [], []  # --- selection changes (each rebuilds all 5,000 highlights)
    rows = [
        37,
        411,
        902,
        1387,
        1811,
        2250,
        2499,
        2761,
        3124,
        3555,
        3999,
        4210,
        4466,
        4801,
        4999,
        100,
        1999,
        3000,
        4000,
        250,
    ]
    mark = heart.mark()
    for row in rows:
        rec.take("gui.highlight_build_ms")
        started = time.perf_counter()
        select_row(window, row)
        selection_costs.append((time.perf_counter() - started) * 1000.0)
        rebuild_costs += rec.take("gui.highlight_build_ms")
        app.processEvents()
    out["selection_change.handler_median_ms"] = median(selection_costs)
    out["selection_change.handler_max_ms"] = max(selection_costs)
    out["selection_change.highlight_rebuild_median_ms"] = median(rebuild_costs)
    out["selection_change.gui_longest_stall_ms"] = heart.longest_stall_ms(mark)

    select_row(window, 0)  # --- the jump to quotation #4,000 (row 3,999)
    app.processEvents()
    mark, started = heart.mark(), time.perf_counter()
    select_row(window, 3_999)
    out["jump_4000.handler_ms"] = (time.perf_counter() - started) * 1000.0
    app.processEvents()
    view.viewport().grab()
    out["jump_4000.until_painted_ms"] = (time.perf_counter() - started) * 1000.0
    out["jump_4000.gui_longest_stall_ms"] = heart.longest_stall_ms(mark)

    with_highlights = scroll_costs(window, app)  # --- scrolling with and without the 5,000 highlights
    view.setExtraSelections([])
    without_highlights = scroll_costs(window, app)
    window._render_highlights()
    out["scroll.with_highlights_median_frame_ms"] = median(with_highlights)
    out["scroll.with_highlights_max_frame_ms"] = max(with_highlights)
    out["scroll.without_highlights_median_frame_ms"] = median(without_highlights)
    out["scroll.without_highlights_max_frame_ms"] = max(without_highlights)
    rec.values.clear()

    small_row = next(
        r
        for r in range(window.documents.count())
        if window.documents.item(r).data(ID_ROLE) == project.small.document_id
    )
    window.documents.setCurrentRow(small_row)  # --- switching documents
    pump(
        app,
        lambda: (
            window.idle and window._binding is not None and window._binding.document_id == project.small.document_id
        ),
    )
    out["memory.after_switch_to_small_private_mb"] = process_memory_mb()[1]
    rec.values.clear()

    paragraph_row = next(
        r
        for r in range(window.documents.count())
        if window.documents.item(r).data(ID_ROLE) == project.paragraph.document_id
    )
    mark, started = heart.mark(), time.perf_counter()  # --- the huge single paragraph
    window.documents.setCurrentRow(paragraph_row)
    pump(
        app,
        lambda: (
            window.idle and window._binding is not None and window._binding.document_id == project.paragraph.document_id
        ),
    )
    out["paragraph.load_total_ms"] = (time.perf_counter() - started) * 1000.0
    out["paragraph.load_gui_longest_stall_ms"] = heart.longest_stall_ms(mark)
    out["paragraph.gui_display_total_ms"] = sum(rec.take("gui.display_total_ms"))
    out["paragraph.gui_highlight_build_ms"] = sum(rec.take("gui.highlight_build_ms"))
    started = time.perf_counter()
    view.viewport().grab()
    out["paragraph.first_full_paint_ms"] = (time.perf_counter() - started) * 1000.0
    out["memory.after_paragraph_loaded_private_mb"] = process_memory_mb()[1]
    for name, row in (("first", 0), ("middle", 200), ("last", 399)):
        mark, started = heart.mark(), time.perf_counter()
        select_row(window, row)
        app.processEvents()
        view.viewport().grab()
        out[f"paragraph.jump_{name}_until_painted_ms"] = (time.perf_counter() - started) * 1000.0
        out[f"paragraph.jump_{name}_gui_longest_stall_ms"] = heart.longest_stall_ms(mark)
    paragraph_scroll = scroll_costs(window, app, frames=30)
    out["paragraph.scroll_median_frame_ms"] = median(paragraph_scroll)
    out["paragraph.scroll_max_frame_ms"] = max(paragraph_scroll)

    mark, started = heart.mark(), time.perf_counter()  # --- close the project
    window.action_close.trigger()
    pump(app, lambda: window.idle)
    out["close.total_ms"] = (time.perf_counter() - started) * 1000.0
    out["memory.after_project_close_private_mb"] = process_memory_mb()[1]
    window.close()
    window.deleteLater()
    app.processEvents()
    rec.values.clear()
    return out


def open_close_cycles(
    template: Path, scratch: Path, app: QApplication, project: Any, cycles: int
) -> tuple[list[float], list[float]]:
    """Per cycle (open - load main document - close project, one window): private bytes (MiB) after the cycle and the
    time to open the project (ms). Cycle 1 opens a fresh copy, so it also takes the protective backup (ADR-004 D8-1);
    later cycles find a verified backup of the unchanged project and reuse it."""
    copied = lp.copy_closed_project(template, scratch / "cycles")
    window = MainWindow(prompts=PathPrompts(copied))
    window.resize(1400, 800)
    window.show()
    app.processEvents()
    memory, opening = [], []
    for _ in range(cycles):
        started = time.perf_counter()
        window.action_open.trigger()
        pump(app, lambda: window.idle)
        opening.append((time.perf_counter() - started) * 1000.0)
        row = next(
            r
            for r in range(window.documents.count())
            if window.documents.item(r).data(ID_ROLE) == project.main.document_id
        )
        window.documents.setCurrentRow(row)
        pump(
            app,
            lambda: (
                window.idle and window._binding is not None and window._binding.document_id == project.main.document_id
            ),
        )
        window.action_close.trigger()
        pump(app, lambda: window.idle)
        memory.append(process_memory_mb()[1])
    window.close()
    window.deleteLater()
    app.processEvents()
    return memory, opening


def tracemalloc_pass(template: Path, scratch: Path, app: QApplication, project: Any) -> dict[str, float]:
    """Python-heap allocation during one open + large-document load (traced, so slow; not a timing)."""
    copied = lp.copy_closed_project(template, scratch / "traced")
    window = MainWindow(prompts=PathPrompts(copied))
    window.resize(1400, 800)
    window.show()
    app.processEvents()
    tracemalloc.start()
    window.action_open.trigger()
    pump(app, lambda: window.idle)
    row = next(
        r for r in range(window.documents.count()) if window.documents.item(r).data(ID_ROLE) == project.main.document_id
    )
    window.documents.setCurrentRow(row)
    pump(
        app,
        lambda: window.idle and window._binding is not None and window._binding.document_id == project.main.document_id,
    )
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    window.close()
    window.deleteLater()
    app.processEvents()
    mib = 1024.0 * 1024.0
    return {"python_heap_current_mb": current / mib, "python_heap_peak_mb": peak / mib}


# --- report ----------------------------------------------------------------------------------------

UNITS = {"_ms": "ms", "_mb": "MiB"}
METHODS = {
    "open": "action_open.trigger() until every request has settled (includes lock, integrity check, protective backup)",
    "main": "documents.setCurrentRow() until the document is displayed and every request has settled",
    "selection_change": "document_quotations.setCurrentRow() over 20 rows; each rebuilds all highlights and scrolls",
    "jump_4000": "setCurrentRow(3999) from row 0; 'until_painted' adds processEvents and a forced viewport paint",
    "scroll": "60 scroll-bar steps top to bottom, each followed by a forced full viewport paint",
    "paragraph": "the one-paragraph document, same methods as the main document",
    "memory": "GetProcessMemoryInfo after gc.collect(); private bytes / working set of the whole process",
    "close": "action_close.trigger() until settled",
}


def unit_of(name: str) -> str:
    return "ms" if name.endswith("_ms") else "MiB" if name.endswith("_mb") else ""


def method_of(name: str) -> str:
    return METHODS.get(name.split(".")[0], "")


def build_report(
    runs: list[dict[str, float]],
    isolated: dict[str, float],
    cycles: tuple[list[float], list[float]],
    traced: dict[str, float],
    setup: Any,
) -> dict[str, Any]:
    memory, opening = cycles
    names = sorted(runs[0])
    metrics = []
    for name in names:
        values = [run[name] for run in runs]
        entry: dict[str, Any] = {
            "id": name,
            "median": median(values),
            "runs": [round(v, 3) for v in values],
            "cold_first_run": round(values[0], 3),
            "warm_median_runs_2_to_n": median(values[1:]) if len(values) > 1 else None,
            "min": round(min(values), 3),
            "max": round(max(values), 3),
            "unit": unit_of(name),
            "method": method_of(name),
        }
        metrics.append(entry)
    for name, value in sorted(isolated.items()):
        metrics.append(
            {"id": f"isolated.{name}", "median": round(value, 3), "runs": [round(value, 3)], "unit": "ms",
             "method": "one measurement on a fresh visible QPlainTextEdit (not a median)"}
        )  # fmt: skip
    return {
        "stack": "python-pyside6",
        "tool": "tools/viewer_benchmark.py (Stage 6a)",
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "versions": {
            "python": sys.version.split()[0],
            "pyside6": pyside_version,
            "qt": qVersion(),
        },
        "corpus": {
            "main_sha256": lc.PINNED["main"]["sha256"],
            "main_cp_length": lc.PINNED["main"]["cp_length"],
            "main_utf16_length": lc.PINNED["main"]["utf16_length"],
            "main_quotations": 5000,
            "paragraph_sha256": lc.PINNED["paragraph"]["sha256"],
            "paragraph_cp_length": lc.PINNED["paragraph"]["cp_length"],
            "paragraph_quotations": 400,
        },
        "setup_not_viewer_performance": {k: round(v, 2) for k, v in setup.timings.items()},
        "project_file_mb": round(setup.file_bytes / 1024**2, 1),
        "metrics": metrics,
        "memory_open_close_cycles": {
            "cycles": len(memory),
            "private_mb_after_each_cycle": [round(v, 1) for v in memory],
            "growth_first_to_last_mb": round(memory[-1] - memory[0], 1),
            "range_mb": round(max(memory) - min(memory), 1),
            "least_squares_slope_mb_per_cycle": round(
                statistics.linear_regression(range(len(memory)), memory).slope, 2
            ),
            "open_ms_each_cycle": [round(v, 1) for v in opening],
            "open_ms_median_cycles_2_to_n_backup_reused": median(opening[1:]),
            "method": "open - load main document - close project, one window, gc.collect() before each reading",
        },
        "python_heap_one_load": {k: round(v, 1) for k, v in traced.items()},
        "tests": [],
        "not_measured": [
            "power use; GPU or compositor timing; perceived smoothness (no human observer)",
            "other machines, display scaling above 1.0, RTL/bidi text, IME input",
            "Narrator or other assistive technology behaviour",
            "memory of the Qt text layout alone (only whole-process figures are available without instrumenting Qt)",
            "a block-scoped highlighter (not implemented; ADR-001 deviation review compares only with M0 figures)",
        ],
        "limitations": [
            "wall-clock timings on one machine with other processes running; medians of the stated number of runs",
            "run 1 is cold for the process; runs 2..n reuse warmed caches (reported separately)",
            "viewport().grab() renders into an image; it approximates but is not the on-screen compositor path",
            "the heartbeat timer cannot see a stall shorter than its 5 ms interval",
        ],
    }


def validate_scratch(raw: str) -> Path:
    path = Path(raw).resolve()
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        raise SystemExit(f"--scratch must be a new or empty folder: {path}")
    repo = Path(__file__).resolve().parents[1]
    if repo in path.parents or path == repo:
        raise SystemExit("--scratch must be outside the repository (it holds a project, backups and 12+ MB files)")
    path.mkdir(parents=True, exist_ok=True)
    return path


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scratch", required=True, help="a new or empty folder outside the repository")
    parser.add_argument("--out", required=True, help="where to write the JSON report")
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--cycles", type=int, default=10)
    args = parser.parse_args(argv)
    if args.runs < 5:
        raise SystemExit("--runs must be at least 5 (medians of fewer runs are not reported)")
    scratch = validate_scratch(args.scratch)
    app = QApplication([])
    if QGuiApplication.platformName() != "windows":
        raise SystemExit(f"native Windows rendering is required, not {QGuiApplication.platformName()!r}")
    print("building the large project (setup, not measured as viewer performance) ...", flush=True)
    project = lp.build_large_project(scratch / "plantilla" / "grande.aspicio", scratch / "fuentes")
    rec = Recorder()
    install_wrappers(rec)
    heart = Heartbeat()
    runs = []
    for index in range(1, args.runs + 1):
        print(f"run {index} of {args.runs} ...", flush=True)
        runs.append(one_run(index, project.path, scratch, app, heart, rec, project))
    print("isolated costs ...", flush=True)
    corpus = lc.main_corpus()
    isolated = isolated_costs(corpus, project.main.revision_id)
    print("open/close cycles ...", flush=True)
    cycles = open_close_cycles(project.path, scratch, app, project, args.cycles)
    print("tracemalloc pass ...", flush=True)
    traced = tracemalloc_pass(project.path, scratch, app, project)
    report = build_report(runs, isolated, cycles, traced, project)
    report["machine"] = machine_description()
    Path(args.out).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"report written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
