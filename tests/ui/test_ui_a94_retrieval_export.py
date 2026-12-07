"""Stage A9.4: "Exportar citas mostradas" in the "Citas codificadas" panel (offscreen, synthetic data).

The real session worker thread runs every query and the export; the destination dialog is scripted
(``FakePrompts.retrieval_exports``). What is checked here is the window's part: when the command is available, that it
exports what the panel shows (by id, in the panel's order), that a cancelled, empty, stale or failed retrieval writes
nothing, and that the project is not changed. The renderers and the snapshot are covered by
``tests/app/test_app_retrieval_export.py``.
"""

import csv
import dataclasses
import io
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QMenu, QToolBar
from tests.ui.test_ui_a92c1_retrieval_filter import ACUTE, Env, Info, build, ids_of
from tests.ui.test_ui_attributes import Held

from aspicioqda.domain.errors import ErrorCode, IntegrityError
from aspicioqda.interchange.coded_quotations import ExportFormat
from aspicioqda.interchange.retrieval_export import RETRIEVAL_CSV_COLUMNS
from aspicioqda.ui import messages
from aspicioqda.ui.main_window import CHANGES, ID_ROLE, MainWindow
from aspicioqda.ui.worker import ExportRetrieval

type Wait = Callable[[Callable[[], bool]], None]


@pytest.fixture
def info(tmp_path: Path) -> Info:
    return build(tmp_path)


@pytest.fixture
def env(window: MainWindow, prompts: Any, wait: Wait, info: Info) -> Env:
    e = Env(window, prompts, wait, info)
    e.open()
    return e


def out(tmp_path: Path, name: str) -> Path:
    folder = tmp_path / "salidas"
    folder.mkdir(exist_ok=True)
    return folder / name


def export_through_window(env: Env, target: Path, fmt: ExportFormat) -> None:
    env.prompts.retrieval_exports.append((target, fmt))
    env.window.action_export_retrieval.trigger()
    env.settle()


def csv_rows(path: Path) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(path.read_bytes().decode("utf-8"), newline=""))
    assert tuple(reader.fieldnames or ()) == RETRIEVAL_CSV_COLUMNS
    return list(reader)


def export_requests(window: MainWindow) -> list[tuple[int, str, str]]:
    return [entry for entry in window.request_log if entry[1] == "ExportRetrieval"]


# --- availability ----------


def test_the_command_is_in_both_menus_and_nowhere_else(env: Env) -> None:
    w = env.window
    assert w.action_export_retrieval.text() == "Exportar citas mostradas" + chr(0x2026)
    menu = w.retrieval_filter_button.menu()
    assert isinstance(menu, QMenu) and menu.actions()[-1] is w.action_export_retrieval
    assert w.coded_quotations.actions()[-1] is w.action_export_retrieval  # also from the keyboard menu key
    assert w.action_export_retrieval not in [a for bar in w.findChildren(QToolBar) for a in bar.actions()]


def test_the_command_needs_a_project_and_a_displayed_retrieval(
    window: MainWindow, prompts: Any, wait: Wait, info: Info
) -> None:
    assert not window.action_export_retrieval.isEnabled()  # no project
    window.export_shown_retrieval()
    assert prompts.retrieval_export_asked == 0 and export_requests(window) == []
    env = Env(window, prompts, wait, info)
    env.open()
    assert not window.action_export_retrieval.isEnabled()  # a project, but no code selected: nothing is shown
    window.export_shown_retrieval()
    assert window.banner.text() == messages.RETRIEVAL_EXPORT_UNAVAILABLE
    assert prompts.retrieval_export_asked == 0 and export_requests(window) == []
    env.code("Raiz")
    assert window.action_export_retrieval.isEnabled()
    window.include_subcodes.setChecked(
        True
    )  # the toggle clears the panel at once: nothing valid is shown until the reply
    assert window._retrieval_shown is None or window.idle
    env.settle()
    assert window.action_export_retrieval.isEnabled()


def test_a_failed_retrieval_leaves_nothing_to_export(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    w = env.window
    env.code("Raiz")
    before = w._retrieval_shown
    assert w.action_export_retrieval.isEnabled() and before is not None

    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise IntegrityError(ErrorCode.INVALID_STORED_RECORD, detail={"reason": "code_hierarchy"})

    monkeypatch.setattr("aspicioqda.ui.worker.retrieve_by_code", broken)
    env.include(True)  # the retrieval is asked again and fails
    assert ids_of(w) == [] and shown_of(env) is None
    assert not w.action_export_retrieval.isEnabled()
    w.export_shown_retrieval()
    assert w.banner.text() == messages.RETRIEVAL_EXPORT_UNAVAILABLE
    assert env.prompts.retrieval_export_asked == 0 and export_requests(w) == []


def test_a_failed_filtered_retrieval_leaves_nothing_to_export_and_never_falls_back(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.unknown_group())  # a group that does not exist: the filtered retrieval fails closed
    assert ids_of(w) == [] and shown_of(env) is None
    assert not w.action_export_retrieval.isEnabled()
    w.export_shown_retrieval()
    assert env.prompts.retrieval_export_asked == 0 and export_requests(w) == []


def test_closing_the_project_clears_the_command(env: Env) -> None:
    env.code("Raiz")
    assert env.window.action_export_retrieval.isEnabled()
    env.window.action_close.trigger()
    env.settle()
    assert env.window._retrieval_shown is None and not env.window.action_export_retrieval.isEnabled()


# --- what is exported ----------


def test_the_export_is_exactly_what_the_panel_shows_with_subcodes(env: Env, tmp_path: Path) -> None:
    w = env.window
    env.code("Raiz")
    env.include(True)
    shown_ids = ids_of(w)
    assert len(shown_ids) == 6
    target = out(tmp_path, "con-subcodigos.csv")
    export_through_window(env, target, ExportFormat.CSV)
    rows = csv_rows(target)
    assert list(dict.fromkeys(r["cita_id"] for r in rows)) == shown_ids  # the panel's quotations, in its order
    assert len(rows) == 7  # c matches twice (Raiz and Hijo)
    assert {r["codigo_nombre"] for r in rows} == {"Raiz", "Hijo"} and "Solo" not in {r["codigo_nombre"] for r in rows}
    assert w.banner_kind == "info" and w.banner.text().startswith("Exportaci\u00f3n completada (CSV): 7 codificaciones")
    assert "6 citas en 3 documentos" in w.banner.text() and "No hab\u00eda filtro" in w.banner.text()
    states = [s for rid, name, s in w.request_log if name == "ExportRetrieval"]
    assert states == ["queued", "running", "completed"]


def test_the_export_of_a_filtered_retrieval_is_the_filtered_panel(env: Env, tmp_path: Path) -> None:
    w = env.window
    env.code("Raiz")
    env.include(True)
    env.apply(env.norte())  # Uno and Dos
    shown_ids = ids_of(w)
    assert 0 < len(shown_ids) < 6
    paths = {fmt: out(tmp_path, f"norte.{fmt.value}") for fmt in ExportFormat}
    for fmt, target in paths.items():
        export_through_window(env, target, fmt)
        assert w.banner.text().startswith("Exportaci\u00f3n completada"), w.banner.text()
    with zipfile.ZipFile(paths[ExportFormat.XLSX], "r") as zf:
        assert "xl/worksheets/sheet3.xml" in zf.namelist()
    rows = csv_rows(paths[ExportFormat.CSV])
    assert list(dict.fromkeys(r["cita_id"] for r in rows)) == shown_ids
    assert {r["filtro_activo"] for r in rows} == {"si"} and {r["incluye_subcodigos"] for r in rows} == {"si"}
    assert env.info.q["e"] not in {r["cita_id"] for r in rows}  # a quotation of Tres, which the filter excludes
    markdown = paths[ExportFormat.MARKDOWN].read_text(encoding="utf-8")
    assert "- Filtro: activo" in markdown and "- Grupo elegido: Norte" in markdown
    assert "Se aplic\u00f3 el filtro de citas activo." in w.banner.text()
    assert str(env.info.docs["Tres"]) not in markdown


def test_unicode_text_reaches_the_file_exactly(env: Env, tmp_path: Path) -> None:
    env.code("Raiz")
    env.include(True)
    target = out(tmp_path, "u.csv")
    export_through_window(env, target, ExportFormat.CSV)
    by_id = {r["cita_id"]: r for r in csv_rows(target)}
    a, b = by_id[env.info.q["a"]], by_id[env.info.q["b"]]
    assert a["cita_texto"] == chr(0x1F600)  # an astral character is one code point
    assert b["cita_texto"] == "cafe" + ACUTE  # NFD stays NFD
    assert (a["inicio_cp"], a["fin_cp"]) == tuple(str(n) for n in env.info.spans["a"][1:])


def test_the_command_changes_nothing_in_the_project(env: Env, tmp_path: Path) -> None:
    w = env.window
    env.code("Raiz")
    env.include(True)
    before = (w.coded_counts.text(), ids_of(w), w.codes.code_count(), w.documents.count())
    export_through_window(env, out(tmp_path, "ro.md"), ExportFormat.MARKDOWN)
    assert (w.coded_counts.text(), ids_of(w), w.codes.code_count(), w.documents.count()) == before
    assert [name for _rid, name, _s in w.request_log if name in {"ApplyCode", "CreateQuotation", "RemoveCoding"}] == []


# --- cancellation, empty and stale ----------


def test_cancelling_the_destination_creates_no_file_and_submits_nothing(env: Env, tmp_path: Path) -> None:
    env.code("Raiz")
    before = env.window.banner.text()
    env.window.action_export_retrieval.trigger()  # the scripted dialog answers "cancelled"
    env.settle()
    assert env.prompts.retrieval_export_asked == 1 and export_requests(env.window) == []
    assert env.window.banner.text() == before
    assert not (tmp_path / "salidas").exists()


def test_an_empty_retrieval_says_so_asks_for_no_destination_and_writes_nothing(env: Env, tmp_path: Path) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.nobody())  # the empty group: a valid, empty result
    assert ids_of(w) == [] and w._retrieval_shown is not None and w._retrieval_shown.is_empty
    assert w.action_export_retrieval.isEnabled()
    target = out(tmp_path, "vacio.csv")
    env.prompts.retrieval_exports.append((target, ExportFormat.CSV))
    w.action_export_retrieval.trigger()
    env.settle()
    assert w.banner.text() == messages.RETRIEVAL_EXPORT_NOTHING and w.banner_kind == "info"
    assert env.prompts.retrieval_export_asked == 0 and export_requests(w) == [] and not target.exists()


def test_a_panel_that_no_longer_matches_the_project_is_refused_and_refreshed(env: Env, tmp_path: Path) -> None:
    w = env.window
    env.code("Raiz")
    env.include(True)
    shown = w._retrieval_shown
    assert shown is not None
    full = ids_of(w)
    quotations = shown.retrieval.quotations
    # the panel claims one quotation fewer than the project has
    w._retrieval_shown = dataclasses.replace(
        shown, retrieval=dataclasses.replace(shown.retrieval, quotations=quotations[:-1])
    )
    target = out(tmp_path, "viejo.csv")
    export_through_window(env, target, ExportFormat.CSV)
    assert w.banner.text() == messages.RETRIEVAL_EXPORT_CHANGED and w.banner_kind == "refusal"
    assert not target.exists()
    assert [s for _r, n, s in w.request_log if n == "ExportRetrieval"] == ["queued", "running", "failed"]
    assert ids_of(w) == full and w._retrieval_shown == shown  # the list was asked for again and is valid again
    export_through_window(env, target, ExportFormat.CSV)  # and now it exports
    assert target.exists() and w.banner.text().startswith("Exportaci\u00f3n completada")


def test_the_refusal_does_not_claim_that_the_list_is_already_updated(env: Env, tmp_path: Path) -> None:
    """A94-05: the replacement retrieval may still be running (or may fail): the text says it is being searched."""
    text = messages.RETRIEVAL_EXPORT_CHANGED
    assert "ha actualizado" not in text and "actualizada" not in text
    assert "Se est\u00e1n buscando de nuevo las citas" in text
    w = env.window
    env.code("Raiz")
    shown = w._retrieval_shown
    assert shown is not None
    w._retrieval_shown = dataclasses.replace(
        shown, retrieval=dataclasses.replace(shown.retrieval, quotations=shown.retrieval.quotations[:-1])
    )
    with Held(w) as held:
        env.prompts.retrieval_exports.append((out(tmp_path, "x.csv"), ExportFormat.CSV))
        w.action_export_retrieval.trigger()
        env.wait(lambda: bool(held.of("ExportRetrieval")))
        w._on_reply(held.of("ExportRetrieval")[0])  # the refusal arrives; the new retrieval is on its way, held
        env.wait(lambda: bool(held.of("LoadCodeRetrieval")))
        assert w.banner.text() == messages.RETRIEVAL_EXPORT_CHANGED
        assert not w.action_export_retrieval.isEnabled()  # nothing is exportable until a valid reply is applied
        w._on_reply(held.of("LoadCodeRetrieval")[0])
        assert w.action_export_retrieval.isEnabled()


def test_a_follow_up_retrieval_that_fails_replaces_the_message_and_leaves_nothing_exportable(
    env: Env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = env.window
    env.code("Raiz")
    shown = w._retrieval_shown
    assert shown is not None
    w._retrieval_shown = dataclasses.replace(
        shown, retrieval=dataclasses.replace(shown.retrieval, quotations=shown.retrieval.quotations[:-1])
    )

    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise IntegrityError(ErrorCode.INVALID_STORED_RECORD, detail={"reason": "code_hierarchy"})

    monkeypatch.setattr("aspicioqda.ui.worker.retrieve_by_code", broken)
    export_through_window(env, out(tmp_path, "y.csv"), ExportFormat.CSV)
    assert w.banner.text() != messages.RETRIEVAL_EXPORT_CHANGED  # the failure of the new retrieval is what is said now
    assert w.banner_kind in ("error", "refusal") and ids_of(w) == [] and shown_of(env) is None
    assert not w.action_export_retrieval.isEnabled()


def test_an_existing_file_is_never_replaced(env: Env, tmp_path: Path) -> None:
    env.code("Raiz")
    target = out(tmp_path, "ya-existe.md")
    target.write_text("no se toca", encoding="utf-8")
    export_through_window(env, target, ExportFormat.MARKDOWN)
    assert target.read_text(encoding="utf-8") == "no se toca"
    assert env.window.banner_kind == "refusal" and "ALREADY_EXISTS" in env.window.banner.text()


def test_an_export_in_flight_blocks_a_second_one(env: Env, tmp_path: Path) -> None:
    w = env.window
    env.code("Raiz")
    assert ExportRetrieval in CHANGES  # a request that writes a file: one at a time, like the other exports
    env.prompts.retrieval_exports.append((out(tmp_path, "uno.md"), ExportFormat.MARKDOWN))
    w.action_export_retrieval.trigger()  # submitted; its reply has not been applied yet
    assert w.change_pending and not w.action_export_retrieval.isEnabled()
    env.prompts.retrieval_exports.append((out(tmp_path, "dos.md"), ExportFormat.MARKDOWN))
    w.export_shown_retrieval()  # refused while the first runs
    assert env.prompts.retrieval_export_asked == 1 and w.banner.text() == messages.OPERATION_IN_PROGRESS
    env.settle()
    assert w.action_export_retrieval.isEnabled() and len(export_requests(w)) == 3  # one request: three transitions
    assert not out(tmp_path, "dos.md").exists()


# --- the destination dialog is modal: what happens under it must not export a superseded result (A94-01) ----------


def nothing_exported(env: Env, target: Path) -> None:
    assert export_requests(env.window) == [] and not target.exists()


def test_a_selection_change_while_the_dialog_is_open_discards_the_destination(env: Env, tmp_path: Path) -> None:
    w = env.window
    env.code("Raiz")
    target = out(tmp_path, "modal.csv")
    env.prompts.retrieval_exports.append((target, ExportFormat.CSV))
    env.prompts.retrieval_destination_hook = lambda: w.codes.select_code(env.info.codes["Solo"])
    w.action_export_retrieval.trigger()
    env.settle()
    assert env.prompts.retrieval_export_asked == 1
    assert w.banner.text() == messages.RETRIEVAL_EXPORT_SUPERSEDED
    nothing_exported(env, target)
    assert env.window.codes.current_code_id() == env.info.codes["Solo"]  # and nothing else was exported in its place


def test_a_delayed_code_tree_reply_that_arrives_under_the_dialog_discards_the_destination(
    env: Env, tmp_path: Path
) -> None:
    """The auditor's sequence: the retrieval is exportable, the dialog is open, a code-tree reply that changes the
    selected code is applied under it, and the destination is then confirmed."""
    w = env.window
    env.code("Raiz")
    target = out(tmp_path, "tree.csv")
    env.prompts.retrieval_exports.append((target, ExportFormat.CSV))
    with Held(w) as held:

        def under_the_dialog() -> None:
            w._reload_codes(select=env.info.codes["Solo"])  # what creating a code asks for
            env.wait(lambda: bool(held.of("LoadCodes")))
            w._on_reply(held.of("LoadCodes")[0])  # the delayed reply is applied: the selection moves to Solo

        env.prompts.retrieval_destination_hook = under_the_dialog
        w.action_export_retrieval.trigger()
        assert w.banner.text() == messages.RETRIEVAL_EXPORT_SUPERSEDED
        nothing_exported(env, target)
        assert w.codes.current_code_id() == env.info.codes["Solo"]
        deliver_all(env, held)  # let everything that was held finish
    env.settle()
    nothing_exported(env, target)


def test_closing_the_project_under_the_dialog_discards_the_destination(env: Env, tmp_path: Path) -> None:
    w = env.window
    env.code("Raiz")
    target = out(tmp_path, "cierre.csv")
    env.prompts.retrieval_exports.append((target, ExportFormat.CSV))

    def close_it() -> None:
        w.action_close.trigger()
        env.settle()

    env.prompts.retrieval_destination_hook = close_it
    w.action_export_retrieval.trigger()
    env.settle()
    assert not w._project_open
    nothing_exported(env, target)


def test_a_change_submitted_under_the_dialog_discards_the_destination(env: Env, tmp_path: Path) -> None:
    w = env.window
    env.code("Raiz")
    target = out(tmp_path, "cambio.csv")
    env.prompts.retrieval_exports.append((target, ExportFormat.CSV))
    env.prompts.code_names.append("Nuevo")

    def add_code() -> None:
        w.action_new_code.trigger()  # a change is now pending

    env.prompts.retrieval_destination_hook = add_code
    w.action_export_retrieval.trigger()
    env.settle()
    nothing_exported(env, target)


def test_an_unchanged_panel_under_the_dialog_still_exports(env: Env, tmp_path: Path) -> None:
    env.code("Raiz")
    target = out(tmp_path, "igual.csv")
    env.prompts.retrieval_destination_hook = lambda: env.window.codes.select_code(env.info.codes["Raiz"])
    export_through_window(env, target, ExportFormat.CSV)
    assert env.prompts.retrieval_export_asked == 1
    # re-selecting the same code is not a change: the window keeps its result and exports it
    assert target.exists() and env.window.banner.text().startswith("Exportaci\u00f3n completada")


# --- the command is off from the moment a refresh begins until its reply is applied (A94-03) ----------


def shown_of(env: Env) -> Any:
    """The window's shown retrieval (a call, so a type checker does not carry an earlier narrowing over)."""
    return env.window._retrieval_shown


def enabled(env: Env) -> bool:
    return env.window.action_export_retrieval.isEnabled()


def row_of(widget: Any, item_id: str) -> int:
    return next(r for r in range(widget.count()) if str(widget.item(r).data(ID_ROLE)) == item_id)


def select_quotation(env: Env, document: str, key: str) -> None:
    w = env.window
    w.documents.setCurrentRow(row_of(w.documents, env.info.docs[document]))
    env.settle()
    w.document_quotations.setCurrentRow(row_of(w.document_quotations, env.info.q[key]))


def deliver_all(env: Env, held: Held) -> None:
    """Apply every held reply, in arrival order, including those that arrive while delivering."""
    done = [0]
    while True:
        env.wait(lambda: len(held.replies) > done[0] or not env.window._pending)
        if done[0] >= len(held.replies):
            return
        reply = held.replies[done[0]]
        done[0] += 1
        if reply.request_id in env.window._pending:
            env.window._on_reply(reply)


def test_adding_a_coding_disables_the_command_until_the_new_retrieval_is_applied(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    before = set(ids_of(w))
    select_quotation(env, "Uno", "g")  # never coded
    assert enabled(env)
    with Held(w) as held:
        w.action_apply.trigger()  # ApplyCode: a change is pending
        env.wait(lambda: bool(held.of("ApplyCode")))
        assert not enabled(env)
        w._on_reply(held.of("ApplyCode")[0])  # the change is done; the refreshes are queued
        env.wait(lambda: bool(held.of("LoadCodeRetrieval")))
        assert ids_of(w) and not enabled(env)  # the old rows may still be shown, but they are not exportable
        assert w._retrieval_shown is None
        deliver_all(env, held)
    env.settle()
    assert enabled(env) and set(ids_of(w)) == before | {env.info.q["g"]}


def test_removing_a_coding_disables_the_command_until_the_new_retrieval_is_applied(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    select_quotation(env, "Uno", "a")  # coded with Raiz only
    assert enabled(env)
    env.prompts.confirmations.append(True)
    with Held(w) as held:
        w.action_remove_coding.trigger()
        env.wait(lambda: bool(held.of("RemoveCoding")))
        assert not enabled(env)
        w._on_reply(held.of("RemoveCoding")[0])
        env.wait(lambda: bool(held.of("LoadCodeRetrieval")))
        assert not enabled(env) and shown_of(env) is None
        deliver_all(env, held)
    env.settle()
    assert enabled(env) and env.info.q["a"] not in ids_of(w)


def test_a_code_tree_refresh_disables_the_command_until_it_is_applied(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.prompts.code_edits.append(("Raiz renombrada", "", None))
    with Held(w) as held:
        w.action_edit_code.trigger()
        env.wait(lambda: bool(held.of("EditCode")))
        w._on_reply(held.of("EditCode")[0])
        env.wait(lambda: bool(held.of("LoadCodes")))
        assert not enabled(env) and shown_of(env) is None  # the tree load is queued and nothing is shown valid
        w._on_reply(held.of("LoadCodes")[0])  # the tree is back; the selection triggers the retrieval, held
        assert not enabled(env)
        deliver_all(env, held)
    env.settle()
    renamed = shown_of(env)
    assert enabled(env) and renamed is not None and renamed.retrieval.code_name == "Raiz renombrada"


def test_a_selection_change_a_toggle_and_a_new_filter_disable_the_command_until_the_reply(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    with Held(w) as held:
        w.codes.select_code(env.info.codes["Solo"])
        assert not enabled(env)
        env.wait(lambda: bool(held.of("LoadCodeRetrieval")))
        assert not enabled(env)
        deliver_all(env, held)
    env.settle()
    assert enabled(env)
    with Held(w) as held:
        w.include_subcodes.setChecked(True)
        assert not enabled(env)
        env.wait(lambda: bool(held.of("LoadCodeRetrieval")))
        assert not enabled(env)
        deliver_all(env, held)
    env.settle()
    assert enabled(env)
    env.prompts.retrieval_filter_choices.append(env.norte())
    with Held(w) as held:
        w.action_filter_retrieval.trigger()
        env.wait(lambda: bool(held.of("LoadRetrievalFilterOptions")))
        w._on_reply(held.of("LoadRetrievalFilterOptions")[0])  # the dialog (scripted) answers; the new criteria apply
        assert not enabled(env) and shown_of(env) is None
        env.wait(lambda: bool(held.of("LoadFilteredCodeRetrieval")))
        assert not enabled(env)
        deliver_all(env, held)
    env.settle()
    assert enabled(env)
    filtered = shown_of(env)
    assert filtered is not None and filtered.criteria == env.norte()
