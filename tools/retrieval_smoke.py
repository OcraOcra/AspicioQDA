r"""Stage 6b native smoke test: the retrieval panel in the real window on the native Windows Qt platform.

    python -I tools\retrieval_smoke.py --scratch <new or empty folder outside the repository>

Builds a small synthetic project (the same shape as the Stage 6b tests: Raiz > Hijo A > Nieto, Hijo B, Igual;
Categoria (not codable) > Igual, Nieta; two documents with an astral character, a ZWJ sequence and a combining mark),
opens it in a visible ``MainWindow``, selects codes, switches "Incluir subcodigos" (also rapidly), activates a result
through a subcode that lives in another document, damages the code hierarchy outside the application (the tree must be
refused and come back when repaired), checks the cursor and the emphasized range against independent
UTF-16 positions, saves window screenshots in the scratch folder, closes the window and checks that the worker has
ended and the project lock is free. It prints one line per check and exits non-zero if any check fails. This is a
scripted smoke test, not a manual accessibility, screen-reader or usability test.
"""

import argparse
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from aspicioqda.app.commands import apply_code, create_code, create_quotation, import_text_document
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.ids import CodeId
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.ui.main_window import HIGHLIGHT_SELECTED, ID_ROLE, MainWindow, QtPrompts

ASTRAL = chr(0x1F600)
ZWJ_SEQUENCE = chr(0x1F469) + chr(0x200D) + chr(0x1F4BB)
ACUTE = chr(0x301)
TEXT_ONE = f"Uno {ASTRAL} dos\ncafe{ACUTE} tres {ZWJ_SEQUENCE} fin\nsiete ocho nueve diez once doce\n"
TEXT_TWO = "dos uno tres cuatro cinco seis\n"


class OpenOnly(QtPrompts):
    def __init__(self, path: Path) -> None:
        self.path = path

    def open_project(self, parent: Any) -> Path | None:
        return self.path


def u16(text: str, cp: int) -> int:
    return len(text[:cp].encode("utf-16-le")) // 2


def build(folder: Path) -> tuple[Path, dict[str, CodeId], dict[str, str], dict[str, tuple[int, int]]]:
    path = folder / "humo.aspicio"
    created = ProjectSession.create(path, project_name="Humo", author_name="Autora")
    assert isinstance(created, SessionOpened)
    session = created.session
    try:
        (folder / "uno.txt").write_bytes(TEXT_ONE.encode())
        (folder / "dos.txt").write_bytes(TEXT_TWO.encode())
        one = import_text_document(session, folder / "uno.txt", name="Uno").document_id
        two = import_text_document(session, folder / "dos.txt", name="Dos").document_id
        c: dict[str, CodeId] = {}
        c["Raiz"] = create_code(session, "Raiz")
        c["A"] = create_code(session, "Hijo A", parent_id=c["Raiz"])
        c["N"] = create_code(session, "Nieto", parent_id=c["A"])
        c["K"] = create_code(session, "Categoria", is_codable=False)
        c["KN"] = create_code(session, "Nieta", parent_id=c["K"])
        zwj = TEXT_ONE.index(ZWJ_SEQUENCE)
        tres = TEXT_TWO.index("tres")
        spans = {"raiz_directa": (one, 0, 3), "nieto_otro_doc": (two, tres, tres + 4), "nieta": (one, zwj, zwj + 1)}
        q = {name: create_quotation(session, d, s, e).quotation_id for name, (d, s, e) in spans.items()}
        apply_code(session, q["raiz_directa"], c["Raiz"])
        apply_code(session, q["nieto_otro_doc"], c["N"])
        apply_code(session, q["nieta"], c["KN"])
        ranges = {name: (s, e) for name, (_d, s, e) in spans.items()}
        return path, c, {"uno": one, "dos": two, **{k: str(v) for k, v in q.items()}}, ranges
    finally:
        session.close()


def damage(path: Path, parent: CodeId, child: CodeId) -> None:
    """Set ``child``'s parent directly in the file (a damaged or repaired copy, outside the application)."""
    raw = sqlite3.connect(path, isolation_level=None)
    try:
        raw.execute("UPDATE code SET parent_id = ? WHERE id = ?", (parent, child))
    finally:
        raw.close()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scratch", required=True)
    args = parser.parse_args(argv)
    scratch = Path(args.scratch).resolve()
    repo = Path(__file__).resolve().parents[1]
    if repo in scratch.parents or scratch == repo:
        raise SystemExit("--scratch must be outside the repository")
    if scratch.exists() and any(scratch.iterdir()):
        raise SystemExit(f"--scratch must be a new or empty folder: {scratch}")
    scratch.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    if QGuiApplication.platformName() != "windows":
        raise SystemExit(f"native Windows rendering is required, not {QGuiApplication.platformName()!r}")
    path, codes, ids, ranges = build(scratch)
    failures: list[str] = []

    def check(label: str, ok: bool, detail: str = "") -> None:
        print(("PASS " if ok else "FAIL ") + label + (f"  [{detail}]" if detail else ""), flush=True)
        if not ok:
            failures.append(label)

    def settle(window: MainWindow, extra: float = 0.2) -> None:
        deadline = time.monotonic() + 60
        while not window.idle:
            if time.monotonic() > deadline:
                raise SystemExit("timed out waiting for the worker")
            app.processEvents()
            time.sleep(0.005)
        end = time.monotonic() + extra
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.005)

    window = MainWindow(prompts=OpenOnly(path))
    window.resize(1200, 700)
    window.show()
    window.action_open.trigger()
    settle(window)
    check(
        "project opened, toggle unchecked and disabled",
        not window.include_subcodes.isChecked() and not window.include_subcodes.isEnabled(),
    )
    window.codes.select_code(codes["Raiz"])
    settle(window)
    check(
        "Raiz selected: toggle enabled, direct list has 1 quotation",
        window.include_subcodes.isEnabled() and window.coded_quotations.count() == 1,
        window.coded_counts.text(),
    )
    window.grab().save(str(scratch / "1_raiz_direct.png"))
    window.include_subcodes.setChecked(True)
    settle(window)
    check(
        "with subcodes: 2 quotations (Raiz direct, Nieto in the other document)",
        window.coded_quotations.count() == 2,
        window.coded_counts.text(),
    )
    window.grab().save(str(scratch / "2_raiz_with_subcodes.png"))
    for _ in range(5):  # rapid toggling
        window.include_subcodes.setChecked(False)
        window.include_subcodes.setChecked(True)
    settle(window)
    check(
        "after rapid toggling the list matches the final (checked) state",
        window.include_subcodes.isChecked() and window.coded_quotations.count() == 2,
    )
    window.codes.select_code(codes["K"])
    settle(window)
    check(
        "non-codable category with subcodes: 1 quotation (Nieta)",
        window.coded_quotations.count() == 1,
        window.coded_counts.text(),
    )
    window.documents.setCurrentRow(1 if window.documents.item(0).data(ID_ROLE) == ids["uno"] else 0)
    settle(window)
    window.codes.select_code(codes["Raiz"])
    settle(window)
    rows = {str(window.coded_quotations.item(r).data(ID_ROLE)): r for r in range(window.coded_quotations.count())}
    window.coded_quotations.itemActivated.emit(window.coded_quotations.item(rows[ids["raiz_directa"]]))
    settle(window, 0.5)
    start, end = ranges["raiz_directa"]
    cursor = window.text_view.textCursor()
    marks = [
        (s.cursor.selectionStart(), s.cursor.selectionEnd())
        for s in window.text_view.extraSelections()
        if s.format.background().color() == HIGHLIGHT_SELECTED
    ]
    visible = window.text_view.viewport().rect().contains(window.text_view.cursorRect())
    check(
        "navigation to the directly coded quotation: exact cursor, one emphasized range, inside the viewport",
        cursor.position() == u16(TEXT_ONE, start) and marks == [(u16(TEXT_ONE, start), u16(TEXT_ONE, end))] and visible,
    )
    window.grab().save(str(scratch / "3_navigated.png"))
    damage(path, codes["N"], codes["A"])  # a cycle written outside the application (Stage 6b.1)
    window._reload_codes()
    settle(window)
    check(
        "damaged hierarchy: the code tree, the list and the counts are cleared",
        window.codes.code_count() == 0 and window.coded_quotations.count() == 0 and window.coded_counts.text() == "",
    )
    check(
        "damaged hierarchy: a refusal message with the stable code is shown",
        window.banner_kind == "refusal" and "INVALID_STORED_RECORD" in window.banner.text(),
        window.banner.text(),
    )
    window.grab().save(str(scratch / "4_damaged_hierarchy.png"))
    damage(path, codes["Raiz"], codes["A"])  # the original parent again, outside the application
    window._reload_codes()
    settle(window)
    check("after the repair outside, the whole tree is back (5 codes)", window.codes.code_count() == 5)
    window.close()
    check("closing ended the worker", window.worker.isFinished())
    try:
        with acquire_project_lock(path, retry_seconds=0):
            free = True
    except Exception:
        free = False
    check("the project lock is free", free)
    print("screenshots:", ", ".join(sorted(p.name for p in scratch.glob("*.png"))))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
