"""Stage 5.8: the code tree, editing and moving codes from the window (offscreen; real worker; synthetic data only).

A code edit is global (the tree, the quotation lists and new exports show it), while unlinking a coding stays local
to one quotation.
"""

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication
from tests.ui.test_ui_coding_navigation import TEXT_A, TEXT_B, Project, row_of, settle, states

from aspicioqda.app import commands
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.errors import ErrorCode, StorageError
from aspicioqda.interchange.coded_quotations import ExportFormat
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.ui import messages
from aspicioqda.ui.main_window import ID_ROLE, MainWindow

type Wait = Callable[[Callable[[], bool]], None]


def label(window: MainWindow, code_id: str) -> str:
    item = window.codes.item_for(code_id)
    assert item is not None
    return item.text(0)


def structure(window: MainWindow) -> list[tuple[int, str]]:
    """(depth, label) of every tree item, in display order, read from the widget itself."""
    found: list[tuple[int, str]] = []

    def visit(item: Any, depth: int) -> None:
        found.append((depth, item.text(0)))
        for i in range(item.childCount()):
            visit(item.child(i), depth + 1)

    for i in range(window.codes.topLevelItemCount()):
        visit(window.codes.topLevelItem(i), 0)
    return found


def code_rows(path: Path) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute("SELECT * FROM code ORDER BY id").fetchall())
    finally:
        conn.close()


def codebook(window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path) -> tuple[Project, dict[str, str]]:
    """Two documents; codes Tema and Categoria > Sub (via "Nuevo subc\u00f3digo"); q_a (Tema, Sub) and q_b (Tema)."""
    p = Project(window, prompts, wait, tmp_path)
    p.create()
    p.import_text("a.txt", TEXT_A)
    p.import_text("b.txt", TEXT_B)
    p.code("Tema")
    p.code("Categoria")
    prompts.code_names.append("Sub")
    window.action_new_subcode.trigger()  # under the selected code, Categoria
    p.settle()
    p.codes["Sub"] = str(window.codes.current_code_id())
    p.show("a.txt")
    q = {"a": p.quote(TEXT_A, TEXT_A.index("\U0001f600"), TEXT_A.index("segunda") + 7, "Tema", "Sub")}
    p.show("b.txt")
    q["b"] = p.quote(TEXT_B, TEXT_B.index("trabaja"), TEXT_B.index("trabaja") + 7, "Tema")
    return p, q


# --- the tree --------------------------------------------------------------------------------------------------------


def test_the_tree_shows_the_hierarchy_with_colour_in_words_and_keeps_expansion_and_selection(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    p, _q = codebook(window, prompts, wait, tmp_path)
    assert structure(window) == [(0, "Categoria (sin color)"), (1, "Sub (sin color)"), (0, "Tema (sin color)")]
    categoria = window.codes.item_for(p.codes["Categoria"])
    assert categoria is not None and categoria.isExpanded()  # expanded by default
    categoria.setExpanded(False)  # the user collapses it
    p.select_code("Tema")
    prompts.code_edits.append(("Tema", "", "#1f77b4"))
    window.action_edit_code.trigger()
    p.settle()
    assert label(window, p.codes["Tema"]) == "Tema (color #1f77b4)"  # never colour alone
    collapsed = window.codes.item_for(p.codes["Categoria"])
    assert collapsed is not None and not collapsed.isExpanded()  # survives the refresh
    assert window.codes.current_code_id() == p.codes["Tema"]  # and so does the selection
    assert window.coded_quotations.count() == 2  # its coded quotations were reloaded


def test_a_code_that_cannot_be_applied_is_marked_and_refused(
    qapp: QApplication, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    path, source = tmp_path / "estudio.aspicio", tmp_path / "t.txt"
    source.write_bytes(b"texto de prueba")
    result = ProjectSession.create(path, project_name="P", author_name="A")
    assert isinstance(result, SessionOpened)
    with result.session as session:
        commands.import_text_document(session, source)
        carpeta = commands.create_code(session, "Carpeta", is_codable=False)
        commands.create_code(session, "Hoja", parent_id=carpeta)
    window = MainWindow(prompts=prompts)
    try:
        prompts.open = path
        window.action_open.trigger()
        settle(window, wait)
        window.documents.setCurrentRow(0)
        settle(window, wait)
        assert structure(window) == [(0, "Carpeta (sin color; categor\u00eda, no se aplica)"), (1, "Hoja (sin color)")]
        window.codes.select_code(carpeta)
        settle(window, wait)
        assert not window.action_quote_code.isEnabled()
        window.create_quotation_and_code()
        assert window.banner.text() == messages.NOT_CODABLE and states(window, "CreateQuotation") == []
    finally:
        window.close()
    with acquire_project_lock(path, retry_seconds=0):
        pass


# --- editing and moving ----------------------------------------------------------------------------------------------


def test_renaming_is_global_in_tree_lists_and_exports(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    p, q = codebook(window, prompts, wait, tmp_path)
    p.select_code("Tema")
    snapshot = window._quotations[q["b"]].text_snapshot
    prompts.code_edits.append(("Tema central", "Una definici\u00f3n", None))
    window.action_edit_code.trigger()
    p.settle()
    assert prompts.edit_shown[-1] == ("Tema", "", None)  # the dialog started from the stored values
    assert window.banner.text() == messages.CODE_EDITED
    assert label(window, p.codes["Tema"]) == "Tema central (sin color)"
    assert window.codes.item_for(p.codes["Tema"]).toolTip(0) == "Una definici\u00f3n"  # type: ignore[union-attr]
    assert p.label(q["b"]).endswith("C\u00f3digos: Tema central")  # the displayed quotation list
    assert all("Tema central" in window.coded_quotations.item(r).text() for r in range(2))
    assert window._quotations[q["b"]].text_snapshot == snapshot
    p.show("a.txt")
    assert p.label(q["a"]).endswith("C\u00f3digos: Sub; Tema central")
    prompts.exports.append((tmp_path / "r.csv", ExportFormat.CSV))
    window.action_export.trigger()
    p.settle()
    exported = (tmp_path / "r.csv").read_text(encoding="utf-8")
    assert exported.count('"Tema central"') == 2 and '"Tema"' not in exported  # one per coding


def test_cancelling_an_edit_or_a_move_changes_nothing(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    p, _q = codebook(window, prompts, wait, tmp_path)
    p.select_code("Tema")
    before = code_rows(p.path)
    window.action_edit_code.trigger()  # the dialog is cancelled (no scripted answer)
    window.action_move_code.trigger()
    p.settle()
    assert states(window, "EditCode") == [] and states(window, "MoveCode") == []
    assert code_rows(p.path) == before


def test_moving_offers_only_valid_parents_and_keeps_codings(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    p, q = codebook(window, prompts, wait, tmp_path)
    p.select_code("Categoria")
    window.action_move_code.trigger()  # cancelled; only to see what is offered
    labels, current = prompts.parents_offered[-1]
    assert labels == ("1. " + messages.ROOT_CHOICE, "2. Tema") and current == 0  # not itself, not its Sub
    p.select_code("Tema")
    prompts.parent_choices.append(1)  # "2. Categoria"
    window.action_move_code.trigger()
    p.settle()
    assert prompts.parents_offered[-1][0][1].endswith("Categoria")
    assert window.banner.text() == messages.CODE_MOVED
    assert structure(window) == [(0, "Categoria (sin color)"), (1, "Sub (sin color)"), (1, "Tema (sin color)")]
    assert window.codes.current_code_id() == p.codes["Tema"] and window.coded_quotations.count() == 2
    prompts.parent_choices.append(0)  # back to the root
    window.action_move_code.trigger()
    p.settle()
    assert structure(window) == [(0, "Categoria (sin color)"), (1, "Sub (sin color)"), (0, "Tema (sin color)")]
    assert p.label(q["b"]).endswith("C\u00f3digos: Tema")


def test_a_refused_edit_reports_and_changes_nothing(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    p, _q = codebook(window, prompts, wait, tmp_path)
    p.select_code("Tema")
    prompts.code_edits.append(("Categoria", "", None))  # a sibling's name
    window.action_edit_code.trigger()
    p.settle()
    assert window.banner_kind == "refusal" and window.banner.text().endswith("(DUPLICATE_NAME)")

    def no_space(*args: object, **kwargs: object) -> None:
        raise StorageError(ErrorCode.INSUFFICIENT_SPACE, detail={"reason": "backup_space"})

    monkeypatch.setattr("aspicioqda.app.session.create_verified_backup", no_space)
    before = code_rows(p.path)
    prompts.code_edits.append(("Otro nombre", "", None))
    window.action_edit_code.trigger()
    p.settle()
    assert window.banner.text().startswith("No se pudo crear ni reutilizar una copia de seguridad verificada")
    assert states(window, "EditCode")[-1] == ["queued", "running", "failed"]
    assert code_rows(p.path) == before and label(window, p.codes["Tema"]) == "Tema (sin color)"


def test_navigation_and_local_removal_still_work_after_code_edits(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    p, q = codebook(window, prompts, wait, tmp_path)
    p.select_code("Tema")
    prompts.code_edits.append(("Renombrado", "", None))
    window.action_edit_code.trigger()
    p.settle()
    p.show("b.txt")
    p.navigate(q["a"])  # from the coded results of the renamed code to document A
    p.settle()
    assert window.text_view.toPlainText() == TEXT_A
    assert window.document_quotations.currentItem().data(ID_ROLE) == q["a"]
    p.remove(q["a"], choice=0)  # offered by name: "Renombrado", then "Sub"
    assert "\u00abRenombrado\u00bb" in prompts.confirmation_texts[-1]
    assert p.label(q["a"]).endswith("C\u00f3digos: Sub")  # unlinked here only
    assert [window.coded_quotations.item(r).data(ID_ROLE) for r in range(window.coded_quotations.count())] == [q["b"]]
    assert label(window, p.codes["Tema"]) == "Renombrado (sin color)"  # the code itself is unchanged


# --- the whole journey -----------------------------------------------------------------------------------------------


def test_end_to_end_codebook_journey(qapp: QApplication, prompts: Any, wait: Wait, tmp_path: Path) -> None:
    """Build a codebook with subcodes, code two documents, rename and recolour, move, navigate, unlink, export,
    close, reopen and verify the same hierarchy, labels and export."""
    window = MainWindow(prompts=prompts)
    try:
        p, q = codebook(window, prompts, wait, tmp_path)
        p.select_code("Sub")
        prompts.code_edits.append(("Subtema", "Definici\u00f3n del subtema", "#2ca02c"))
        window.action_edit_code.trigger()
        p.settle()
        p.select_code("Tema")
        prompts.parent_choices.append(1)  # under Categoria
        window.action_move_code.trigger()
        p.settle()
        assert structure(window) == [
            (0, "Categoria (sin color)"),
            (1, "Subtema (color #2ca02c)"),
            (1, "Tema (sin color)"),
        ]
        p.navigate(q["a"])
        p.settle()
        assert p.label(q["a"]).endswith("C\u00f3digos: Subtema; Tema")
        p.remove(q["a"], choice=1)  # "Tema" was applied here by mistake
        assert p.label(q["a"]).endswith("C\u00f3digos: Subtema")
        prompts.exports.append((tmp_path / "antes.csv", ExportFormat.CSV))
        window.action_export.trigger()
        p.settle()
        before = structure(window)
        window.action_close.trigger()
        p.settle()
        prompts.open = p.path
        window.action_open.trigger()
        p.settle()
        assert structure(window) == before
        p.show("a.txt")
        assert p.label(q["a"]).endswith("C\u00f3digos: Subtema")
        p.show("b.txt")
        assert p.label(q["b"]).endswith("C\u00f3digos: Tema")
        prompts.exports.append((tmp_path / "despues.csv", ExportFormat.CSV))
        window.action_export.trigger()
        p.settle()
        assert (tmp_path / "antes.csv").read_bytes() == (tmp_path / "despues.csv").read_bytes()
        data = (tmp_path / "antes.csv").read_text(encoding="utf-8")
        assert data.count('"Subtema"') == 1 and data.count('"Tema"') == 1 and '"Sub"' not in data
        assert row_of(window.documents, p.documents["b.txt"]) == 1
    finally:
        window.close()
    assert window.worker.isFinished()
    with acquire_project_lock(p.path, retry_seconds=0):
        pass
