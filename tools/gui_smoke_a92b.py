r"""Stage A9.2b native GUI smoke test of the standalone retrieval-filter dialog. Windows; synthetic data only.

    python -I tools\gui_smoke_a92b.py [--shots <folder>]

Opens the real ``RetrievalFilterDialog`` modally on the **native Windows Qt platform**, with synthetic options (no
project, no SQLite, no main window) and drives it with real key events from a timer set up by this script:

1. the dialog opens with a previously selected filter, including a document, a group and an attribute that no longer
   exist and a selected value nobody holds; the preselected choices are inspected and the dialog is grabbed;
2. the keyboard walk: Space checks the first document, Down moves, Space checks the next, Tab leaves the list;
3. **Aplicar** returns the new filter; **Cancelar** and Escape return ``None``; **Quitar todos** unchecks everything;
4. a document list with very long names does not change the dialog's minimum or initial size.

Prints one JSON object with what was observed; exit status 0 only if every check holds. A scripted smoke test is not a
manual accessibility review and certifies nothing about assistive technology.
"""

import argparse
import json
import sys
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication, QDialog, QWidget

from aspicioqda.app.document_filters import AttributeChoices, DocumentFilterOptions, GroupChoice, ValueChoice
from aspicioqda.app.retrieval import DocumentChoice, RetrievalFilterOptions
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.ids import AttributeId, DocumentGroupId, DocumentId
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER, RetrievalFilter
from aspicioqda.ui import messages
from aspicioqda.ui.filter_dialog import RetrievalFilterDialog


def doc(n: int) -> DocumentId:
    return DocumentId(f"00000000-0000-4000-8000-{n:012x}")


NFC = "Educaci\u00f3n"
NFD = unicodedata.normalize("NFD", NFC)
G1 = DocumentGroupId("00000000-0000-4000-8000-0000000000a1")
SECTOR = AttributeId("00000000-0000-4000-8000-0000000000b1")
ACTIVO = AttributeId("00000000-0000-4000-8000-0000000000b2")
GONE_GROUP = DocumentGroupId("00000000-0000-4000-8000-0000000000ff")
GONE_ATTRIBUTE = AttributeId("00000000-0000-4000-8000-0000000000fe")
LONG_NAME = "Entrevista con un nombre de documento extraordinariamente largo para comprobar el recorte " * 3


def options(long_names: bool = False) -> RetrievalFilterOptions:
    names = ["Entrevista 01", "Entrevista 02", "Grupo focal", "Grupo focal", NFC, NFD]
    if long_names:
        names[0] = LONG_NAME
    return RetrievalFilterOptions(
        tuple(DocumentChoice(doc(i + 1), name) for i, name in enumerate(names)),
        DocumentFilterOptions(
            len(names),
            (GroupChoice(G1, "Norte", 3),),
            (
                AttributeChoices(SECTOR, "Sector", AttributeType.TEXT, (ValueChoice(NFC, 2), ValueChoice(NFD, 1)), 3),
                AttributeChoices(
                    ACTIVO, "Activo", AttributeType.BOOLEAN, (ValueChoice("true", 2), ValueChoice("false", 1)), 3
                ),
            ),
        ),
    )


def press(modal: QWidget, label: str) -> None:
    for button in modal.findChildren(QAbstractButton):
        if button.text() == label:
            button.click()
            return
    raise AssertionError(f"button {label!r} not found")


def run_dialog(
    app: QApplication,
    offered: RetrievalFilterOptions,
    current: RetrievalFilter,
    step: Callable[[RetrievalFilterDialog], None],
    failures: list[str],
) -> RetrievalFilter | None:
    """Open the dialog modally, run ``step`` against it from a timer, and return what ``ask`` returned."""

    def run() -> None:
        modal = app.activeModalWidget()
        try:
            assert isinstance(modal, RetrievalFilterDialog), f"unexpected modal widget {modal!r}"
            step(modal)
        except Exception as exc:  # never leave a modal dialog open: the run would hang
            failures.append(f"{type(exc).__name__}: {exc}")
            if isinstance(modal, QDialog):
                modal.reject()

    QTimer.singleShot(400, run)
    return RetrievalFilterDialog.ask(None, offered, current)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--shots")
    args = parser.parse_args(argv)
    shots = Path(args.shots).resolve() if args.shots else None
    if shots is not None:
        shots.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    facts: dict[str, Any] = {"platform": app.platformName(), "checks": {}, "geometry": {}}
    checks: dict[str, bool] = facts["checks"]
    failures: list[str] = []
    checks["native_platform"] = app.platformName() == "windows"

    stale = RetrievalFilter.of(
        [doc(2), doc(99)],
        DocumentFilter.of(
            [G1, GONE_GROUP],
            [
                AttributeCondition(SECTOR, frozenset({NFD, "desaparecido"}), False),
                AttributeCondition(ACTIVO, frozenset(), True),
                AttributeCondition(GONE_ATTRIBUTE, frozenset({"x"}), False),
            ],
        ),
    )
    seen: dict[str, Any] = {}

    def inspect(modal: RetrievalFilterDialog) -> None:
        seen["size"] = [modal.width(), modal.height()]
        seen["labels"] = modal.labels()
        seen["current"] = modal.retrieval_filter() == stale
        seen["zero_count"] = any(t.endswith("(0)") and "desaparecido" in t for t in modal.labels())
        seen["stale_items"] = sum(1 for _i, d in modal._choices() if d[0].startswith("stale"))
        if shots is not None:
            modal.grab().save(str(shots / "01-preselected.png"))
        modal.reject()

    result = run_dialog(app, options(), stale, inspect, failures)
    checks["preselected_roundtrip"] = bool(seen.get("current"))
    checks["cancel_returns_none"] = result is None
    checks["zero_count_value_listed"] = bool(seen.get("zero_count"))
    checks["three_stale_references_listed"] = seen.get("stale_items") == 3
    facts["geometry"]["dialog"] = seen.get("size")
    facts["texts"] = seen.get("labels")

    def keyboard(modal: RetrievalFilterDialog) -> None:
        tree = modal.tree
        tree.setFocus()
        QTest.keyClick(tree, Qt.Key.Key_Space)
        QTest.keyClick(tree, Qt.Key.Key_Down)
        QTest.keyClick(tree, Qt.Key.Key_Space)
        seen["keyboard"] = sorted(modal.retrieval_filter().document_ids)
        QTest.keyClick(modal, Qt.Key.Key_Tab)
        seen["tab_left_tree"] = modal.focusWidget() is not tree
        if shots is not None:
            modal.grab().save(str(shots / "02-keyboard.png"))
        press(modal, messages.FILTER_APPLY)

    result = run_dialog(app, options(), EMPTY_RETRIEVAL_FILTER, keyboard, failures)
    checks["keyboard_checks_two_documents"] = len(seen.get("keyboard", [])) == 2
    checks["tab_leaves_the_list"] = bool(seen.get("tab_left_tree"))
    checks["apply_returns_the_filter"] = result is not None and result.document_ids == frozenset(
        seen.get("keyboard", [])
    )

    def clear_then_apply(modal: RetrievalFilterDialog) -> None:
        press(modal, messages.FILTER_CLEAR_ALL)
        seen["cleared"] = modal.retrieval_filter().is_empty and modal.isVisible()
        press(modal, messages.FILTER_APPLY)

    result = run_dialog(app, options(), stale, clear_then_apply, failures)
    checks["clear_all_then_apply_is_empty"] = bool(seen.get("cleared")) and result == EMPTY_RETRIEVAL_FILTER

    def escape(modal: RetrievalFilterDialog) -> None:
        QTest.keyClick(modal, Qt.Key.Key_Escape)

    checks["escape_cancels"] = run_dialog(app, options(), stale, escape, failures) is None

    short, wide = (
        RetrievalFilterDialog(None, options(), EMPTY_RETRIEVAL_FILTER),
        RetrievalFilterDialog(None, options(long_names=True), EMPTY_RETRIEVAL_FILTER),
    )
    facts["geometry"]["minimum_short"] = [short.minimumSizeHint().width(), short.minimumSizeHint().height()]
    facts["geometry"]["minimum_long_names"] = [wide.minimumSizeHint().width(), wide.minimumSizeHint().height()]
    checks["long_names_add_no_minimum_size"] = short.minimumSizeHint() == wide.minimumSizeHint()
    checks["long_names_add_no_initial_size"] = short.sizeHint() == wide.sizeHint()
    wide.show()
    app.processEvents()
    facts["geometry"]["long_names_shown"] = [wide.width(), wide.height()]
    checks["long_names_do_not_widen_the_dialog"] = wide.width() <= max(540, wide.minimumSizeHint().width())
    wide.close()
    short.close()

    checks["no_script_failures"] = not failures
    facts["failures"] = failures
    print(json.dumps(facts, ensure_ascii=False, indent=2))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
