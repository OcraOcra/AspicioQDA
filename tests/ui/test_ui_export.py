"""Stage 5.5: "Exportar resultados..." in the window, through the session worker (offscreen; synthetic data only)."""

import threading
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication

from aspicioqda.interchange import coded_quotations
from aspicioqda.interchange.coded_quotations import ExportFormat
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.ui import messages
from aspicioqda.ui.main_window import EXPORT_FILTER_BY_FORMAT, EXPORT_FILTERS, MainWindow, export_choice

type Wait = Callable[[Callable[[], bool]], None]
TEXT = 'Primera l\u00ednea con \U0001f600 y cafe\u0301.\n=1+1 "citado", coma\nTercera l\u00ednea.\n'


def settle(window: MainWindow, wait: Wait) -> None:
    wait(lambda: window.idle)


def u16(text: str, cp: int) -> int:
    return len(text[:cp].encode("utf-16-le")) // 2


def coded_project(window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path, *, code: bool = True) -> Path:
    """A project with one document and one multi-line quotation, coded with "Tema" when ``code``."""
    path = tmp_path / "estudio.aspicio"
    prompts.new = (path, "Proyecto sint\u00e9tico", "Autora sint\u00e9tica")
    window.action_new.trigger()
    settle(window, wait)
    source = tmp_path / "entrevista.txt"
    source.write_bytes(TEXT.encode())
    prompts.imports = [source]
    window.action_import.trigger()
    settle(window, wait)
    prompts.code_names = ["Tema"]
    window.action_new_code.trigger()
    settle(window, wait)
    start, end = TEXT.index("\U0001f600"), TEXT.index("coma") + 4
    cursor = window.text_view.textCursor()
    cursor.setPosition(u16(TEXT, start))
    cursor.setPosition(u16(TEXT, end), QTextCursor.MoveMode.KeepAnchor)
    window.text_view.setTextCursor(cursor)
    (window.action_quote_code if code else window.action_quote).trigger()
    settle(window, wait)
    return path


def export_via_window(window: MainWindow, prompts: Any, wait: Wait, target: Path, fmt: ExportFormat) -> None:
    prompts.exports = [(target, fmt)]
    window.action_export.trigger()
    assert window.banner.text() == messages.EXPORT_STARTED or window.idle
    settle(window, wait)


def states(window: MainWindow, kind: str) -> list[list[str]]:
    by_id: dict[int, list[str]] = {}
    for request_id, name, state in window.request_log:
        if name == kind:
            by_id.setdefault(request_id, []).append(state)
    return [by_id[i] for i in sorted(by_id)]


def lock_is_free(path: Path) -> bool:
    with acquire_project_lock(path, retry_seconds=0):
        return True


def test_the_format_selector_offers_markdown_csv_text_and_xlsx() -> None:
    assert EXPORT_FILTERS == "Markdown (*.md);;CSV (*.csv);;Texto (*.txt);;Excel (*.xlsx)"
    assert export_choice("C:/x/informe", EXPORT_FILTER_BY_FORMAT[ExportFormat.TEXT]) == (
        Path("C:/x/informe.txt"),
        ExportFormat.TEXT,
    )
    assert export_choice("C:/x/libro", EXPORT_FILTER_BY_FORMAT[ExportFormat.XLSX]) == (
        Path("C:/x/libro.xlsx"),
        ExportFormat.XLSX,
    )
    assert export_choice("C:/x/tabla.CSV", EXPORT_FILTER_BY_FORMAT[ExportFormat.MARKDOWN]) == (
        Path("C:/x/tabla.CSV"),
        ExportFormat.CSV,
    )  # a suffix the user typed decides
    assert export_choice("C:/x/hoja.XLSX", EXPORT_FILTER_BY_FORMAT[ExportFormat.MARKDOWN]) == (
        Path("C:/x/hoja.XLSX"),
        ExportFormat.XLSX,
    )
    assert export_choice("C:/x/notas.v2", EXPORT_FILTER_BY_FORMAT[ExportFormat.MARKDOWN])[0].name == "notas.v2.md"


def test_exporting_all_four_formats_from_the_window(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    coded_project(window, prompts, wait, tmp_path)
    snapshot = TEXT[TEXT.index("\U0001f600") : TEXT.index("coma") + 4]
    out = tmp_path / "salida"
    out.mkdir()
    for fmt in ExportFormat:
        target = out / f"resultados.{fmt.value}"
        export_via_window(window, prompts, wait, target, fmt)
        assert window.banner_kind == "info" and window.banner.text().startswith("Exportaci\u00f3n completada")
        assert messages.EXPORT_PRIVACY in window.banner.text() and str(out) not in window.banner.text()
        assert "1 codificaci\u00f3n de 1 cita en 1 documento" in window.banner.text()
        if fmt is ExportFormat.XLSX:
            with zipfile.ZipFile(target, "r") as zf:
                sheet2 = zf.read("xl/worksheets/sheet2.xml").decode("utf-8")
            assert snapshot in sheet2
        else:
            data = target.read_text(encoding="utf-8", newline="")
            if fmt is ExportFormat.CSV:
                assert "\"'=1+1" not in data and '""citado""' in data  # the quotation starts with the emoji: no guard
            else:
                assert f"\n{snapshot}\n" in data  # exact, multi-line, emoji and combining mark kept
    assert sorted(p.name for p in out.iterdir()) == [
        "resultados.csv",
        "resultados.md",
        "resultados.txt",
        "resultados.xlsx",
    ]
    assert [s[-1] for s in states(window, "ExportResults")] == ["completed"] * 4


def test_an_existing_destination_is_refused_in_spanish(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    coded_project(window, prompts, wait, tmp_path)
    target = tmp_path / "resultados.md"
    target.write_bytes(b"anterior")
    export_via_window(window, prompts, wait, target, ExportFormat.MARKDOWN)
    assert window.banner_kind == "refusal" and window.banner.text() == (
        f"{messages.EXPORT_ERRORS['ALREADY_EXISTS']} (ALREADY_EXISTS)"
    )
    assert target.read_bytes() == b"anterior" and window.action_export.isEnabled()


def test_nothing_to_export_and_failures_are_reported(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    coded_project(window, prompts, wait, tmp_path, code=False)
    export_via_window(window, prompts, wait, tmp_path / "vacio.csv", ExportFormat.CSV)
    assert window.banner.text() == messages.NOTHING_TO_EXPORT and not (tmp_path / "vacio.csv").exists()
    window.document_quotations.setCurrentRow(0)  # code the existing quotation; destination checks follow
    window.action_apply.trigger()
    settle(window, wait)

    export_via_window(window, prompts, wait, tmp_path / "no-existe" / "x.md", ExportFormat.MARKDOWN)
    assert window.banner_kind == "refusal" and "(NOT_FOUND)" in window.banner.text()

    def denied(*args: object) -> object:
        raise PermissionError(13, "denied")

    monkeypatch.setattr("aspicioqda.storage.export_file.os.open", denied)
    export_via_window(window, prompts, wait, tmp_path / "x.md", ExportFormat.MARKDOWN)
    assert window.banner.text() == f"{messages.EXPORT_ERRORS['ACCESS_DENIED']} (ACCESS_DENIED)"
    assert not (tmp_path / "x.md").exists()


def test_the_export_runs_on_the_worker_and_is_exclusive_and_busy(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    coded_project(window, prompts, wait, tmp_path)
    entered, release = threading.Event(), threading.Event()
    threads: list[int] = []
    real = coded_quotations.export_coded_quotations

    def held(*args: Any) -> Any:
        threads.append(threading.get_ident())
        entered.set()
        assert release.wait(30)
        return real(*args)

    monkeypatch.setattr("aspicioqda.ui.worker.export_coded_quotations", held)
    target = tmp_path / "resultados.txt"
    prompts.exports = [(target, ExportFormat.TEXT), (tmp_path / "segunda.txt", ExportFormat.TEXT)]
    window.action_export.trigger()
    window.action_export.trigger()  # disabled while the first export is pending
    window.export_results()  # refused as well
    assert window.banner.text() == messages.OPERATION_IN_PROGRESS and len(prompts.exports) == 1
    wait(lambda: states(window, "ExportResults") == [["queued", "running"]])
    assert window.busy_indicator.text() == messages.BUSY["ExportResults"]
    assert not window.action_export.isEnabled() and not window.action_close.isEnabled()
    release.set()
    settle(window, wait)
    assert threads and threads[0] != threading.get_ident()  # the session's thread, not the GUI thread
    assert target.exists() and not (tmp_path / "segunda.txt").exists()
    assert window.busy_indicator.text() == "" and window.action_export.isEnabled()


def test_closing_the_window_during_an_export_lets_it_finish(
    qapp: QApplication, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = MainWindow(prompts=prompts)
    path = coded_project(window, prompts, wait, tmp_path)
    entered, release = threading.Event(), threading.Event()
    real = coded_quotations.export_coded_quotations

    def held(*args: Any) -> Any:
        entered.set()
        assert release.wait(30)
        return real(*args)

    monkeypatch.setattr("aspicioqda.ui.worker.export_coded_quotations", held)
    target = tmp_path / "resultados.md"
    prompts.exports = [(target, ExportFormat.MARKDOWN)]
    window.action_export.trigger()
    wait(entered.is_set)
    QTimer.singleShot(100, release.set)
    window.close()
    assert window.worker.isFinished() and lock_is_free(path)
    assert target.exists() and states(window, "ExportResults") == [["queued", "running", "completed", "discarded"]]
    assert [p.name for p in tmp_path.iterdir() if p.name.endswith(".partial")] == []


def test_export_after_closing_and_reopening_is_identical(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    path = coded_project(window, prompts, wait, tmp_path)
    first = tmp_path / "antes.csv"
    export_via_window(window, prompts, wait, first, ExportFormat.CSV)
    window.action_close.trigger()
    settle(window, wait)
    assert not window.action_export.isEnabled()
    prompts.open = path
    window.action_open.trigger()
    settle(window, wait)
    second = tmp_path / "despues.csv"
    export_via_window(window, prompts, wait, second, ExportFormat.CSV)
    assert first.read_bytes() == second.read_bytes()
