"""Stage 5.9: "Exportar libro de c\u00f3digos" in the window, through the session worker (offscreen; synthetic data)."""

import csv
import io
import sqlite3
import threading
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from tests.ui.test_ui_codebook import codebook
from tests.ui.test_ui_coding_navigation import Project, states

from aspicioqda.interchange import codebook as codebook_module
from aspicioqda.interchange.coded_quotations import ExportFormat
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.ui import messages
from aspicioqda.ui.main_window import MainWindow

type Wait = Callable[[Callable[[], bool]], None]


def export_codebook(window: MainWindow, prompts: Any, wait: Wait, target: Path, fmt: ExportFormat) -> None:
    prompts.codebook_exports.append((target, fmt))
    window.action_export_codebook.trigger()
    assert window.banner.text() == messages.CODEBOOK_STARTED or window.idle
    wait(lambda: window.idle)


def coding_rows(path: Path) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute("SELECT * FROM coding ORDER BY id").fetchall())
    finally:
        conn.close()


def test_all_four_formats_from_the_codebook_toolbar(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    p, _q = codebook(window, prompts, wait, tmp_path)
    out = tmp_path / "salida"
    out.mkdir()
    assert window.action_export_codebook.isEnabled()
    for fmt in ExportFormat:
        export_codebook(window, prompts, wait, out / f"libro.{fmt.value}", fmt)
        assert window.banner_kind == "info" and window.banner.text().startswith("Libro de c\u00f3digos exportado")
        assert "3 c\u00f3digos (2 en la ra\u00edz, 0 categor\u00edas que no se aplican), 3 codificaciones directas" in (
            window.banner.text()
        )
        assert messages.CODEBOOK_PRIVACY_REMINDER in window.banner.text() and str(out) not in window.banner.text()
    assert sorted(f.name for f in out.iterdir()) == ["libro.csv", "libro.md", "libro.txt", "libro.xlsx"]
    rows = list(csv.DictReader(io.StringIO((out / "libro.csv").read_text(encoding="utf-8"), newline="")))
    assert [r["codigo_id"] for r in rows] == window.codes.code_ids()  # the same order as the tree
    assert {r["codigo_id"]: r["codigo_superior_id"] for r in rows}[p.codes["Sub"]] == p.codes["Categoria"]
    with zipfile.ZipFile(out / "libro.xlsx", "r") as zf:
        assert "xl/worksheets/sheet2.xml" in zf.namelist()
    assert [s[-1] for s in states(window, "ExportCodebook")] == ["completed"] * 4


def test_empty_codebook_existing_destination_and_cancel(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    p = Project(window, prompts, wait, tmp_path)
    p.create()
    export_codebook(window, prompts, wait, tmp_path / "vacio.md", ExportFormat.MARKDOWN)
    assert window.banner.text() == messages.CODEBOOK_EMPTY and not (tmp_path / "vacio.md").exists()
    p.code("Tema")
    target = tmp_path / "libro.txt"
    target.write_bytes(b"anterior")
    export_codebook(window, prompts, wait, target, ExportFormat.TEXT)
    assert window.banner_kind == "refusal" and window.banner.text().endswith("(ALREADY_EXISTS)")
    assert target.read_bytes() == b"anterior"
    count = len(states(window, "ExportCodebook"))
    window.action_export_codebook.trigger()  # the save dialog is cancelled
    assert len(states(window, "ExportCodebook")) == count


def test_the_export_runs_on_the_worker_exclusively_and_survives_closing(
    qapp: QApplication, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = MainWindow(prompts=prompts)
    p, _q = codebook(window, prompts, wait, tmp_path)
    entered, release = threading.Event(), threading.Event()
    threads: list[int] = []
    real = codebook_module.export_codebook

    def held(*args: Any) -> Any:
        threads.append(threading.get_ident())
        entered.set()
        assert release.wait(30)
        return real(*args)

    monkeypatch.setattr("aspicioqda.ui.worker.export_codebook", held)
    target = tmp_path / "libro.csv"
    prompts.codebook_exports.append((target, ExportFormat.CSV))
    window.action_export_codebook.trigger()
    wait(lambda: entered.is_set() and window.busy_indicator.text() == messages.BUSY["ExportCodebook"])
    assert not window.action_export_codebook.isEnabled() and not window.action_edit_code.isEnabled()
    window.export_codebook()  # refused while the export is pending
    assert window.banner.text() == messages.OPERATION_IN_PROGRESS
    QTimer.singleShot(100, release.set)
    window.close()
    assert threads and threads[0] != threading.get_ident()
    assert window.worker.isFinished() and target.exists()
    assert states(window, "ExportCodebook") == [["queued", "running", "completed", "discarded"]]
    assert [f.name for f in tmp_path.iterdir() if f.name.endswith(".partial")] == []
    with acquire_project_lock(p.path, retry_seconds=0):
        pass


def test_end_to_end_codebook_export_follows_edits_and_survives_reopening(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    p, _q = codebook(window, prompts, wait, tmp_path)
    codings = coding_rows(p.path)
    p.select_code("Tema")
    prompts.code_edits.append(("Tema revisado", "Definici\u00f3n\nen dos l\u00edneas", "#9467bd"))
    window.action_edit_code.trigger()
    p.settle()
    prompts.parent_choices.append(1)  # under Categoria
    window.action_move_code.trigger()
    p.settle()
    export_codebook(window, prompts, wait, tmp_path / "antes.md", ExportFormat.MARKDOWN)
    export_codebook(window, prompts, wait, tmp_path / "antes.csv", ExportFormat.CSV)
    rows = {
        r["codigo_id"]: r for r in csv.DictReader(io.StringIO((tmp_path / "antes.csv").read_text("utf-8"), newline=""))
    }
    tema = rows[p.codes["Tema"]]
    assert (tema["codigo_nombre"], tema["descripcion"], tema["color"]) == (
        "Tema revisado",
        "Definici\u00f3n\nen dos l\u00edneas",
        "#9467bd",
    )
    assert tema["codigo_superior_id"] == p.codes["Categoria"] and tema["nivel"] == "2"
    assert tema["codificaciones_directas"] == "2" and rows[p.codes["Sub"]]["codificaciones_directas"] == "1"
    assert coding_rows(p.path) == codings  # editing and moving never touched a coding
    md = (tmp_path / "antes.md").read_text(encoding="utf-8")
    assert "```text\nDefinici\u00f3n\nen dos l\u00edneas\n```" in md
    window.action_close.trigger()
    p.settle()
    prompts.open = p.path
    window.action_open.trigger()
    p.settle()
    export_codebook(window, prompts, wait, tmp_path / "despues.md", ExportFormat.MARKDOWN)
    export_codebook(window, prompts, wait, tmp_path / "despues.csv", ExportFormat.CSV)
    for suffix in ("md", "csv"):
        assert (tmp_path / f"antes.{suffix}").read_bytes() == (tmp_path / f"despues.{suffix}").read_bytes()
