"""The standalone retrieval-filter dialog (Stage A9.2b): built without showing it, driven by widget calls and keys.

It only collects choices and returns a new immutable ``RetrievalFilter`` of ids and exact stored values. It reuses the
A7.6 ``DocumentFilterDialog`` for groups and attributes (one implementation of "Sin valor", canonical values and
look-alike labels) and adds the documents. What it must guarantee: documents are selected by stable id (never by name),
a selected reference that no longer exists is shown and can be unchecked, never dropped silently, Cancel changes
nothing, and it neither reads nor writes any storage. Synthetic data only.
"""

import ast
import dataclasses
import sqlite3
import unicodedata
from pathlib import Path

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QTreeWidgetItem

from aspicioqda.app.document_filters import (
    AttributeChoices,
    DocumentFilterOptions,
    GroupChoice,
    ValueChoice,
)
from aspicioqda.app.retrieval import DocumentChoice, RetrievalFilterOptions
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.document_filter import EMPTY_FILTER, AttributeCondition, DocumentFilter
from aspicioqda.domain.ids import AttributeId, DocumentGroupId, DocumentId
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER, RetrievalFilter, passes
from aspicioqda.ui import filter_dialog, messages
from aspicioqda.ui.filter_dialog import DocumentFilterDialog, RetrievalFilterDialog

NFC = "caf\u00e9"
NFD = unicodedata.normalize("NFD", NFC)
D1 = DocumentId("00000000-0000-4000-8000-0000000000d1")
D2 = DocumentId("00000000-0000-4000-8000-0000000000d2")
D3 = DocumentId("00000000-0000-4000-8000-0000000000d3")
D4 = DocumentId("00000000-0000-4000-8000-0000000000d4")
D5 = DocumentId("00000000-0000-4000-8000-0000000000d5")
GONE_DOC = DocumentId("00000000-0000-4000-8000-0000000000ee")
G1 = DocumentGroupId("00000000-0000-4000-8000-000000000001")
G2 = DocumentGroupId("00000000-0000-4000-8000-000000000002")
GONE_GROUP = DocumentGroupId("00000000-0000-4000-8000-0000000000ff")
TEXT = AttributeId("00000000-0000-4000-8000-000000000011")
NUMBER = AttributeId("00000000-0000-4000-8000-000000000012")
FLAG = AttributeId("00000000-0000-4000-8000-000000000013")
GONE_ATTRIBUTE = AttributeId("00000000-0000-4000-8000-0000000000aa")


def filters() -> DocumentFilterOptions:
    return DocumentFilterOptions(
        5,
        (GroupChoice(G2, "\u00c1rea", 4), GroupChoice(G1, "Norte", 6)),
        (
            AttributeChoices(
                TEXT,
                "Sector",
                AttributeType.TEXT,
                (ValueChoice(NFC, 2), ValueChoice(NFD, 1), ValueChoice("otro", 3)),
                3,
            ),
            AttributeChoices(NUMBER, "Cifra", AttributeType.NUMBER, (ValueChoice("-1.5", 1), ValueChoice("10", 2)), 2),
            AttributeChoices(
                FLAG, "Activo", AttributeType.BOOLEAN, (ValueChoice("true", 2), ValueChoice("false", 1)), 2
            ),
        ),
    )


def options() -> RetrievalFilterOptions:
    return RetrievalFilterOptions(
        (
            DocumentChoice(D1, "Entrevista 01"),
            DocumentChoice(D2, "Entrevista 02"),
            DocumentChoice(D3, "Grupo focal"),
            DocumentChoice(D4, "Grupo focal"),  # the same name as D3: only the id tells them apart
            DocumentChoice(D5, "\u00c1lbum"),
        ),
        filters(),
    )


def make(
    selected: RetrievalFilter = EMPTY_RETRIEVAL_FILTER, offered: RetrievalFilterOptions | None = None
) -> RetrievalFilterDialog:
    return RetrievalFilterDialog(None, options() if offered is None else offered, selected)


def item_of(dialog: DocumentFilterDialog, text_part: str) -> QTreeWidgetItem:
    for item, _data in dialog._choices():
        if text_part in item.text(0):
            return item
    raise AssertionError(f"no choice contains {text_part!r}: {dialog.labels()}")


def item_with(dialog: DocumentFilterDialog, *data: str) -> QTreeWidgetItem:
    for item, found in dialog._choices():
        if found == data:
            return item
    raise AssertionError(f"no choice {data!r}: {[d for _i, d in dialog._choices()]}")


def check(item: QTreeWidgetItem, on: bool = True) -> None:
    item.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)


def sections(dialog: DocumentFilterDialog) -> list[str]:
    tops = [dialog.tree.topLevelItem(i) for i in range(dialog.tree.topLevelItemCount())]
    return [t.text(0) for t in tops if t is not None]


def checked_ids(dialog: DocumentFilterDialog) -> list[tuple[str, ...]]:
    return [data for item, data in dialog._choices() if item.checkState(0) == Qt.CheckState.Checked]


# --- the contract: criteria in, criteria out -------------------------------------------------------------------------


def test_empty_criteria_give_an_empty_filter_and_nothing_is_checked(qapp: QApplication) -> None:
    dialog = make()
    assert dialog.retrieval_filter() == EMPTY_RETRIEVAL_FILTER and dialog.retrieval_filter().is_empty
    assert checked_ids(dialog) == []
    assert sections(dialog)[0] == filter_dialog.RETRIEVAL_DOCUMENTS_SECTION  # documents first, then groups, attributes
    assert sections(dialog)[1] == messages.FILTER_GROUPS_SECTION


def test_documents_are_listed_in_spanish_collation_with_their_stable_ids_behind_the_labels(qapp: QApplication) -> None:
    dialog = make()
    labels = [t for t in dialog.labels() if t.startswith(("Entrevista", "Grupo", "\u00c1lbum"))]
    assert labels[0] == "\u00c1lbum"  # "Album" sorts with the As, not after Z
    assert labels[1:3] == ["Entrevista 01", "Entrevista 02"]
    # two documents with exactly the same name stay two choices; the label tells them apart by a short id
    twins = [t for t in labels if t.startswith("Grupo focal")]
    assert len(twins) == 2 and twins[0] != twins[1]
    assert any(D3[:8] in t for t in twins) and any(D4[:8] in t for t in twins)
    assert item_with(dialog, "document", D3).text(0) != item_with(dialog, "document", D4).text(0)


def test_document_only_selection_returns_the_ids_not_the_names(qapp: QApplication) -> None:
    dialog = make()
    check(item_with(dialog, "document", D4))
    check(item_with(dialog, "document", D1))
    built = dialog.retrieval_filter()
    assert built == RetrievalFilter.of([D1, D4]) and built.documents == EMPTY_FILTER
    assert isinstance(built, RetrievalFilter) and built is not EMPTY_RETRIEVAL_FILTER


def test_combined_documents_groups_and_attributes_use_the_expected_semantics(qapp: QApplication) -> None:
    dialog = make()
    check(item_with(dialog, "document", D1))
    check(item_with(dialog, "document", D2))
    check(item_with(dialog, "group", G1))
    check(item_with(dialog, "group", G2))
    check(item_with(dialog, "value", TEXT, "otro"))
    check(item_with(dialog, "value", TEXT, NFC))
    check(item_with(dialog, "value", NUMBER, "10"))
    built = dialog.retrieval_filter()
    assert built.document_ids == frozenset({D1, D2})
    assert built.documents.group_ids == frozenset({G1, G2})
    assert built.documents.condition_for(TEXT) == AttributeCondition(TEXT, frozenset({"otro", NFC}), False)
    assert built.documents.condition_for(NUMBER) == AttributeCondition(NUMBER, frozenset({"10"}), False)
    assert built.documents.condition_for(FLAG) is None  # an attribute with nothing checked imposes nothing
    # documents OR; documents AND groups AND attributes (the domain predicate, not a copy in the dialog)
    ok = {TEXT: "otro", NUMBER: "10"}
    assert passes(built, D1, {G1}, ok)
    assert not passes(built, D3, {G1}, ok)  # not a selected document
    assert not passes(built, D1, set(), ok)  # no selected group
    assert not passes(built, D1, {G2}, {TEXT: "otro"})  # NUMBER has no value, and "Sin valor" is not checked
    assert not passes(built, D1, {G2}, {**ok, TEXT: "x"})  # not one of the TEXT values


CRITERIA = [
    EMPTY_RETRIEVAL_FILTER,
    RetrievalFilter.of([D2]),
    RetrievalFilter.of([], DocumentFilter(frozenset({G1}))),
    RetrievalFilter.of([D1, D5], DocumentFilter.of([G2], [AttributeCondition(FLAG, frozenset({"false"}), True)])),
    RetrievalFilter.of(
        [D3],
        DocumentFilter.of(
            [G1, G2],
            [
                AttributeCondition(TEXT, frozenset({NFD, "otro"}), False),
                AttributeCondition(NUMBER, frozenset({"-1.5", "10"}), True),
                AttributeCondition(FLAG, frozenset(), True),
            ],
        ),
    ),
]


@pytest.mark.parametrize("criteria", CRITERIA)
def test_the_criteria_it_is_given_come_back_unchanged(qapp: QApplication, criteria: RetrievalFilter) -> None:
    assert make(criteria).retrieval_filter() == criteria


def test_references_that_no_longer_exist_are_shown_checked_and_kept_until_unchecked(qapp: QApplication) -> None:
    stale = RetrievalFilter.of(
        [D1, GONE_DOC],
        DocumentFilter.of(
            [G1, GONE_GROUP],
            [
                AttributeCondition(GONE_ATTRIBUTE, frozenset({"x", "y"}), True),
                AttributeCondition(FLAG, frozenset({"true"}), False),
            ],
        ),
    )
    dialog = make(stale)
    assert dialog.retrieval_filter() == stale  # nothing was silently dropped because the options do not know it
    assert sections(dialog)[0] == filter_dialog.RETRIEVAL_STALE_SECTION
    for kind, ident in (("stale_document", GONE_DOC), ("stale_group", GONE_GROUP), ("stale_attribute", GONE_ATTRIBUTE)):
        item = item_with(dialog, kind, ident)
        assert item.checkState(0) == Qt.CheckState.Checked and ident in item.toolTip(0)
    check(item_with(dialog, "stale_group", GONE_GROUP), False)
    check(item_with(dialog, "stale_attribute", GONE_ATTRIBUTE), False)
    check(item_with(dialog, "stale_document", GONE_DOC), False)
    assert dialog.retrieval_filter() == RetrievalFilter.of(
        [D1], DocumentFilter.of([G1], [AttributeCondition(FLAG, frozenset({"true"}), False)])
    )
    # a reference that exists is never listed as one that does not
    assert not any(data[0].startswith("stale") and data[1] in {D1, G1, FLAG} for _i, data in dialog._choices())


def test_no_stale_section_when_every_reference_is_known(qapp: QApplication) -> None:
    assert filter_dialog.RETRIEVAL_STALE_SECTION not in sections(make(CRITERIA[-1]))


# --- apply, cancel, clear ---------------------------------------------------------------------------------------------


def test_apply_accepts_cancel_rejects_and_the_original_criteria_never_change(qapp: QApplication) -> None:
    original = CRITERIA[3]
    snapshot = dataclasses.replace(original)
    dialog = make(original)
    dialog.show()
    check(item_with(dialog, "document", D1), False)
    check(item_with(dialog, "document", D2))
    cancel = next(b for b in dialog.buttons.buttons() if b.text() == messages.FILTER_CANCEL)
    cancel.click()
    assert dialog.result() == dialog.DialogCode.Rejected
    assert original == snapshot and original.document_ids == frozenset({D1, D5})  # frozen: the input is untouched
    other = make(original)
    other.show()
    check(item_with(other, "document", D2))
    other.apply_button.click()
    assert other.result() == other.DialogCode.Accepted
    assert other.retrieval_filter().document_ids == frozenset({D1, D2, D5})
    assert original.document_ids == frozenset({D1, D5})


def test_ask_returns_the_new_filter_when_applied_and_none_when_cancelled(qapp: QApplication) -> None:
    def press_later(label: str, tick: int = 0) -> None:
        def press() -> None:
            modal = qapp.activeModalWidget()
            assert isinstance(modal, RetrievalFilterDialog)
            if tick:
                check(item_with(modal, "document", D2))
            next(b for b in modal.buttons.buttons() if b.text() == label).click()

        QTimer.singleShot(50, press)

    press_later(messages.FILTER_APPLY, tick=1)
    assert RetrievalFilterDialog.ask(None, options(), CRITERIA[1]) == RetrievalFilter.of([D2])
    check_again = RetrievalFilter.of([D1])
    press_later(messages.FILTER_CANCEL)
    assert RetrievalFilterDialog.ask(None, options(), check_again) is None
    assert check_again == RetrievalFilter.of([D1])


def test_clear_all_unchecks_documents_groups_attributes_and_stale_references(qapp: QApplication) -> None:
    dialog = make(
        RetrievalFilter.of(
            [D1, GONE_DOC], DocumentFilter.of([G1, GONE_GROUP], [AttributeCondition(FLAG, frozenset({"true"}), True)])
        )
    )
    dialog.show()
    assert not dialog.retrieval_filter().is_empty
    dialog.clear_button.click()
    assert dialog.retrieval_filter().is_empty and checked_ids(dialog) == []
    assert dialog.isVisible() and dialog.result() != dialog.DialogCode.Accepted  # clearing does not close the dialog
    check(item_with(dialog, "document", D5))
    assert dialog.retrieval_filter() == RetrievalFilter.of([D5])
    dialog.close()


# --- canonical values, false versus missing, zero counts -------------------------------------------------------------


def test_values_are_the_exact_canonical_text_not_the_label(qapp: QApplication) -> None:
    dialog = make()
    assert "-1,5 (1)" in dialog.labels() and "S\u00ed (2)" in dialog.labels()  # how a person reads them
    check(item_of(dialog, "-1,5"))
    check(item_of(dialog, "S\u00ed"))
    built = dialog.retrieval_filter().documents
    assert built.condition_for(NUMBER) == AttributeCondition(NUMBER, frozenset({"-1.5"}), False)
    assert built.condition_for(FLAG) == AttributeCondition(FLAG, frozenset({"true"}), False)


def test_false_and_missing_are_different_choices(qapp: QApplication) -> None:
    dialog = make()
    only_false = item_with(dialog, "value", FLAG, "false")
    missing = item_with(dialog, "missing", FLAG)
    assert only_false.text(0) != missing.text(0)
    check(missing)
    assert dialog.retrieval_filter().documents.condition_for(FLAG) == AttributeCondition(FLAG, frozenset(), True)
    check(only_false)
    assert dialog.retrieval_filter().documents.condition_for(FLAG) == AttributeCondition(
        FLAG, frozenset({"false"}), True
    )
    check(missing, False)
    assert dialog.retrieval_filter().documents.condition_for(FLAG) == AttributeCondition(
        FLAG, frozenset({"false"}), False
    )
    # a document with no value for FLAG passes the missing-only filter and fails the false-only one
    assert passes(
        RetrievalFilter.of([], DocumentFilter.of([], [AttributeCondition(FLAG, frozenset(), True)])), D1, set(), {}
    )
    assert not passes(dialog.retrieval_filter(), D1, set(), {})


def test_a_selected_value_nobody_holds_is_listed_with_count_zero_and_not_substituted(qapp: QApplication) -> None:
    selected = RetrievalFilter.of(
        [D1], DocumentFilter.of([G1], [AttributeCondition(TEXT, frozenset({"desaparecido", "otro"}), False)])
    )
    dialog = make(selected)
    ghost = item_of(dialog, "desaparecido")
    assert ghost.text(0).endswith("(0)") and ghost.checkState(0) == Qt.CheckState.Checked
    assert messages.FILTER_ZERO_COUNT_TIP in ghost.toolTip(0)
    assert dialog.retrieval_filter() == selected
    assert not [t for t in dialog.labels() if "desaparecido" in t and not t.endswith("(0)")]
    check(ghost, False)
    assert dialog.retrieval_filter().documents.condition_for(TEXT) == AttributeCondition(
        TEXT, frozenset({"otro"}), False
    )


def test_zero_count_values_are_added_inside_the_dialog_and_options_are_not_mutated(qapp: QApplication) -> None:
    offered = options()
    before = dataclasses.astuple(offered)
    make(RetrievalFilter.of([], DocumentFilter.of([], [AttributeCondition(NUMBER, frozenset({"99"}), False)])), offered)
    assert dataclasses.astuple(offered) == before  # the DTO is frozen; the extra choice lives in the dialog only


# --- empty collections ------------------------------------------------------------------------------------------------


def test_empty_option_collections_show_hints_and_an_empty_filter(qapp: QApplication) -> None:
    dialog = make(offered=RetrievalFilterOptions((), DocumentFilterOptions(0, (), ())))
    assert dialog.retrieval_filter().is_empty and dialog.labels() == []
    top = [dialog.tree.topLevelItem(i) for i in range(dialog.tree.topLevelItemCount())]
    hints = [(c.text(0) if (c := t.child(0)) is not None else "") for t in top if t is not None and t.childCount()]
    assert hints == [filter_dialog.RETRIEVAL_NO_DOCUMENTS, messages.FILTER_NO_GROUPS, messages.FILTER_NO_ATTRIBUTES]
    dialog.show()
    dialog.clear_button.click()
    dialog.apply_button.click()
    assert dialog.result() == dialog.DialogCode.Accepted and dialog.retrieval_filter().is_empty


def test_stale_references_survive_empty_options(qapp: QApplication) -> None:
    stale = RetrievalFilter.of(
        [GONE_DOC], DocumentFilter.of([GONE_GROUP], [AttributeCondition(GONE_ATTRIBUTE, frozenset({"x"}))])
    )
    dialog = make(stale, RetrievalFilterOptions((), DocumentFilterOptions(0, (), ())))
    assert dialog.retrieval_filter() == stale and len(dialog.labels()) == 3


# --- Unicode ----------------------------------------------------------------------------------------------------------


def test_look_alike_document_names_are_separate_choices_with_their_code_points(qapp: QApplication) -> None:
    nbsp = "Entrevista" + chr(0xA0) + "01"
    offered = RetrievalFilterOptions(
        (
            DocumentChoice(D1, NFC),
            DocumentChoice(D2, NFD),
            DocumentChoice(D3, "Entrevista 01"),
            DocumentChoice(D4, nbsp),
            DocumentChoice(D5, "con espacio "),
        ),
        DocumentFilterOptions(5, (), ()),
    )
    dialog = make(offered=offered)
    labels = {d: item_with(dialog, "document", d).text(0) for d in (D1, D2, D3, D4, D5)}
    assert len(set(labels.values())) == 5
    assert "U+00E9" in labels[D1] and "U+0301" in labels[D2]
    assert "U+00A0@11" in labels[D4] and "U+0020@11" in labels[D3]  # look-alikes both name their code points
    assert "U+0020@12" in labels[D5]  # a trailing space is made visible
    check(item_with(dialog, "document", D2))
    assert dialog.retrieval_filter().document_ids == frozenset({D2})  # the NFD document, exactly


def test_nfc_and_nfd_values_stay_separate_choices_in_the_retrieval_dialog(qapp: QApplication) -> None:
    dialog = make()
    nfc = next(t for t in dialog.labels() if "U+00E9" in t)
    nfd = next(t for t in dialog.labels() if "U+0301" in t)
    assert nfc.endswith("(2)") and nfd.endswith("(1)")
    check(item_with(dialog, "value", TEXT, NFD))
    assert dialog.retrieval_filter().documents.condition_for(TEXT) == AttributeCondition(TEXT, frozenset({NFD}), False)


# --- keyboard ---------------------------------------------------------------------------------------------------------


def test_the_dialog_works_from_the_keyboard(qapp: QApplication) -> None:
    dialog = make()
    dialog.show()
    qapp.processEvents()
    tree = dialog.tree
    tree.setFocus()
    first = tree.currentItem()
    assert first is not None and first.data(0, filter_dialog.CHOICE_ROLE) == ("document", D5)  # first, in collation
    assert tree.accessibleName() == filter_dialog.RETRIEVAL_CHOICES_ACCESSIBLE
    QTest.keyClick(tree, Qt.Key.Key_Space)
    assert dialog.retrieval_filter().document_ids == frozenset({D5})
    QTest.keyClick(tree, Qt.Key.Key_Down)
    QTest.keyClick(tree, Qt.Key.Key_Space)
    assert dialog.retrieval_filter().document_ids == frozenset({D5, D1})
    QTest.keyClick(tree, Qt.Key.Key_Space)
    assert dialog.retrieval_filter().document_ids == frozenset({D5})
    for _ in range(40):  # arrows may rest on a heading but never on a hint row (headings are not checkable)
        QTest.keyClick(tree, Qt.Key.Key_Down)
        current = tree.currentItem()
        assert current is not None
        assert current.data(0, filter_dialog.CHOICE_ROLE) is not None or current.parent() is None
    for _ in range(80):
        QTest.keyClick(tree, Qt.Key.Key_Up)
    current = tree.currentItem()
    assert current is not None and current.text(0) == filter_dialog.RETRIEVAL_DOCUMENTS_SECTION  # the top heading
    QTest.keyClick(tree, Qt.Key.Key_Down)
    current = tree.currentItem()
    assert current is not None and current.data(0, filter_dialog.CHOICE_ROLE) == ("document", D5)
    QTest.keyClick(dialog, Qt.Key.Key_Tab)
    assert dialog.focusWidget() is not tree  # Tab leaves the list for the buttons
    dialog.close()


def test_escape_cancels_and_the_default_button_applies(qapp: QApplication) -> None:
    dialog = make(CRITERIA[1])
    dialog.show()
    qapp.processEvents()
    check(item_with(dialog, "document", D1))
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert dialog.result() == QDialog.DialogCode.Rejected and not dialog.isVisible()
    other = make(CRITERIA[1])
    other.show()
    qapp.processEvents()
    assert other.apply_button.isDefault()
    other.apply_button.setFocus()
    QTest.keyClick(other, Qt.Key.Key_Return)
    assert other.result() == QDialog.DialogCode.Accepted and other.retrieval_filter() == CRITERIA[1]


def test_the_visible_texts_are_spanish_and_name_every_choice(qapp: QApplication) -> None:
    dialog = make()
    assert (
        dialog.windowTitle() == filter_dialog.RETRIEVAL_TITLE and dialog.windowTitle() != messages.FILTER_DIALOG_TITLE
    )
    assert dialog.explanation.text() == filter_dialog.RETRIEVAL_EXPLANATION
    for token in ("(O)", "(Y)", "Documentos", "grupos", "atributo", "Sin valor", "exacta"):
        assert token in filter_dialog.RETRIEVAL_EXPLANATION
    assert {b.text() for b in dialog.buttons.buttons()} == {
        messages.FILTER_APPLY,
        messages.FILTER_CANCEL,
        messages.FILTER_CLEAR_ALL,
    }
    for item, _data in dialog._choices():
        assert item.toolTip(0) and item.text(0)


# --- geometry ---------------------------------------------------------------------------------------------------------


def test_long_names_never_widen_the_dialog_and_the_tooltip_keeps_the_whole_name(qapp: QApplication) -> None:
    long_name = "Entrevista con un nombre de documento extraordinariamente largo \U0001f469\u200d\U0001f4bb " * 8
    short = make()
    wide = make(offered=RetrievalFilterOptions((DocumentChoice(D1, long_name), DocumentChoice(D2, "b")), filters()))
    assert wide.minimumSizeHint() == short.minimumSizeHint() and wide.sizeHint() == short.sizeHint()
    assert item_with(wide, "document", D1).toolTip(0).startswith(long_name.strip()[:40])
    assert wide.tree.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    wide.show()
    qapp.processEvents()
    assert (wide.width(), wide.height()) == (short.width(), short.height()) == (540, 560) or wide.width() <= 540
    wide.close()


def test_the_minimum_size_is_that_of_the_document_dialog_and_independent_of_the_content(qapp: QApplication) -> None:
    many = RetrievalFilterOptions(
        tuple(
            DocumentChoice(DocumentId(f"00000000-0000-4000-8000-{n:012x}"), f"Documento {n:04d}") for n in range(300)
        ),
        filters(),
    )
    big, small = make(offered=many), make()
    assert big.minimumSizeHint() == small.minimumSizeHint()
    assert big.tree.minimumWidth() == small.tree.minimumWidth() == 360
    assert (
        small.minimumSizeHint().width() <= DocumentFilterDialog(None, filters(), EMPTY_FILTER).minimumSizeHint().width()
    )
    big.show()
    qapp.processEvents()
    assert big.width() == 540 and big.height() == 560
    big.resize(big.minimumSizeHint())
    qapp.processEvents()
    assert big.width() >= big.minimumSizeHint().width() and big.tree.width() >= 360
    big.close()


# --- no storage, no persistence, no navigator state -------------------------------------------------------------------


def test_the_dialog_reads_and_writes_no_storage(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_a: object, **_k: object) -> None:
        raise AssertionError("the dialog touched SQLite")

    monkeypatch.setattr(sqlite3, "connect", refuse)
    monkeypatch.chdir(tmp_path)
    dialog = make(CRITERIA[4])
    dialog.show()
    dialog.clear_button.click()
    check(item_with(dialog, "document", D1))
    dialog.apply_button.click()
    assert dialog.retrieval_filter() == RetrievalFilter.of([D1])
    assert list(tmp_path.iterdir()) == []  # nothing was written next to the working directory


def test_the_module_imports_no_storage_no_settings_and_no_main_window() -> None:
    tree = ast.parse(Path(filter_dialog.__file__).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
            imported.update(f"{node.module}.{alias.name}" for alias in node.names)
    forbidden = (
        "sqlite3",
        "aspicioqda.storage",
        "aspicioqda.ui.main_window",
        "aspicioqda.ui.worker",
        "PySide6.QtCore.QSettings",
    )
    assert not [name for name in imported if name.startswith(forbidden)], imported
    assert "QSettings" not in Path(filter_dialog.__file__).read_text(encoding="utf-8")


def test_the_dialog_is_independent_of_any_window_or_navigator_state(qapp: QApplication) -> None:
    first, second = make(CRITERIA[1]), make()
    assert first.parent() is None and second.parent() is None
    assert first.retrieval_filter() != second.retrieval_filter()  # each dialog holds only what it was given
    assert second.retrieval_filter().is_empty


# --- the A7.6 dialog is untouched -------------------------------------------------------------------------------------


def test_the_document_filter_dialog_still_ignores_unknown_references_and_has_no_documents(qapp: QApplication) -> None:
    selected = DocumentFilter.of([G2, GONE_GROUP], [AttributeCondition(FLAG, frozenset({"true"}), True)])
    plain = DocumentFilterDialog(None, filters(), selected)
    assert plain.criteria().group_ids == frozenset({G2})  # A7.6 behaviour: unknown ids are not invented, not kept
    assert plain.windowTitle() == messages.FILTER_DIALOG_TITLE and plain.objectName() == "documentFilter"
    assert not [d for _i, d in plain._choices() if d[0].startswith(("document", "stale"))]


def test_the_group_and_attribute_part_is_exactly_the_inherited_dialogs(qapp: QApplication) -> None:
    selected = CRITERIA[4]
    retrieval = make(selected)
    plain = DocumentFilterDialog(None, filters(), selected.documents)
    assert retrieval.criteria() == plain.criteria() == selected.documents
    assert (
        retrieval.labels()[len(retrieval.labels()) - len(plain.labels()) :] == plain.labels()
    )  # same labels, in order
