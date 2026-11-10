"""The real document-filter dialog (Stage A7.6): built without showing it, driven by widget calls and key events.

It only collects choices (ids and exact stored values). What it must guarantee: stored values are listed as separate
choices with their counts, texts that could look alike get their code points, "Sin valor" is a choice of its own, a
selected value that nobody holds any more is listed with count 0 and can be unchecked, and everything works from the
keyboard.
"""

import unicodedata

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTreeWidgetItem

from aspicioqda.app.document_filters import (
    AttributeChoices,
    DocumentFilterOptions,
    GroupChoice,
    ValueChoice,
    include_selected,
)
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.document_filter import EMPTY_FILTER, AttributeCondition, DocumentFilter
from aspicioqda.domain.ids import AttributeId, DocumentGroupId
from aspicioqda.ui import messages
from aspicioqda.ui.filter_dialog import DocumentFilterDialog

NFC = "caf\u00e9"
NFD = unicodedata.normalize("NFD", NFC)
G1 = DocumentGroupId("00000000-0000-4000-8000-000000000001")
G2 = DocumentGroupId("00000000-0000-4000-8000-000000000002")
TEXT = AttributeId("00000000-0000-4000-8000-000000000011")
NUMBER = AttributeId("00000000-0000-4000-8000-000000000012")
FLAG = AttributeId("00000000-0000-4000-8000-000000000013")
UNKNOWN_GROUP = DocumentGroupId("00000000-0000-4000-8000-0000000000ff")


def options() -> DocumentFilterOptions:
    return DocumentFilterOptions(
        10,
        (GroupChoice(G2, "\u00c1rea", 4), GroupChoice(G1, "Norte", 6)),
        (
            AttributeChoices(
                TEXT,
                "Sector",
                AttributeType.TEXT,
                (ValueChoice(NFC, 2), ValueChoice(NFD, 1), ValueChoice("otro", 3), ValueChoice("x ", 1)),
                3,
            ),
            AttributeChoices(NUMBER, "Cifra", AttributeType.NUMBER, (ValueChoice("-1.5", 1), ValueChoice("10", 2)), 7),
            AttributeChoices(
                FLAG, "Activo", AttributeType.BOOLEAN, (ValueChoice("true", 4), ValueChoice("false", 1)), 5
            ),
        ),
    )


def make(selected: DocumentFilter = EMPTY_FILTER) -> DocumentFilterDialog:
    return DocumentFilterDialog(None, include_selected(options(), selected), selected)


def item_of(dialog: DocumentFilterDialog, text_part: str) -> QTreeWidgetItem:
    for item, _data in dialog._choices():
        if text_part in item.text(0):
            return item
    raise AssertionError(f"no choice contains {text_part!r}: {dialog.labels()}")


def check(item: QTreeWidgetItem, on: bool = True) -> None:
    item.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)


def test_the_dialog_lists_groups_and_attribute_values_with_their_counts(qapp: QApplication) -> None:
    dialog = make()
    labels = dialog.labels()
    assert "Norte (6)" in labels and "\u00c1rea (4)" in labels
    assert f"{messages.NO_VALUE_CHECK} (3)" in labels and f"{messages.NO_VALUE_CHECK} (7)" in labels
    assert "10 (2)" in labels and "-1,5 (1)" in labels  # numbers read with a decimal comma
    assert "-1,5 (1)" in labels and "S\u00ed (4)" in labels and "No (1)" in labels
    assert dialog.criteria() == EMPTY_FILTER and "(O)" in messages.FILTER_DIALOG_EXPLANATION
    assert "(Y)" in messages.FILTER_DIALOG_EXPLANATION  # the brief OR / AND explanation is part of the dialog


def test_nfc_and_nfd_texts_are_separate_choices_that_show_their_code_points(qapp: QApplication) -> None:
    dialog = make()
    nfc = next(t for t in dialog.labels() if "U+00E9" in t)
    nfd = next(t for t in dialog.labels() if "U+0301@5" in t)
    assert nfc.endswith("(2)") and nfd.endswith("(1)") and nfc != nfd
    plain = next(t for t in dialog.labels() if t.startswith("otro"))
    assert "U+" not in plain  # an unambiguous text needs no annotation
    assert any(t.startswith("x ") and "U+0020@2" in t for t in dialog.labels())  # trailing space made visible
    check(item_of(dialog, "U+0301@5"))
    chosen = dialog.criteria().condition_for(TEXT)
    assert chosen is not None and chosen.values == frozenset({NFD})  # the exact decomposed text, not the label


def test_criteria_hold_ids_and_exact_values_with_or_inside_an_attribute(qapp: QApplication) -> None:
    dialog = make()
    check(item_of(dialog, "Norte"))
    check(item_of(dialog, "otro"))
    check(item_of(dialog, "U+00E9"))
    check(item_of(dialog, "10 (2)"))
    check(item_of(dialog, "No (1)"))
    built = dialog.criteria()
    assert built.group_ids == frozenset({G1})
    assert built.condition_for(TEXT) == AttributeCondition(TEXT, frozenset({"otro", NFC}), False)
    assert built.condition_for(NUMBER) == AttributeCondition(NUMBER, frozenset({"10"}), False)
    assert built.condition_for(FLAG) == AttributeCondition(FLAG, frozenset({"false"}), False)
    assert built.attribute_ids == tuple(sorted(built.attribute_ids))  # the canonical order


def test_sin_valor_is_its_own_choice_and_a_missing_only_condition_is_valid(qapp: QApplication) -> None:
    dialog = make()
    check(item_of(dialog, f"{messages.NO_VALUE_CHECK} (5)"))  # Activo: no value
    only_missing = dialog.criteria().condition_for(FLAG)
    assert only_missing == AttributeCondition(FLAG, frozenset(), True)
    check(item_of(dialog, "No (1)"))
    assert dialog.criteria().condition_for(FLAG) == AttributeCondition(FLAG, frozenset({"false"}), True)


def test_a_selected_value_nobody_holds_is_listed_with_count_zero_and_can_be_unchecked(qapp: QApplication) -> None:
    selected = DocumentFilter.of([G1], [AttributeCondition(TEXT, frozenset({"desaparecido", "otro"}), False)])
    dialog = make(selected)
    ghost = item_of(dialog, "desaparecido")
    assert ghost.text(0).endswith("(0)") and ghost.checkState(0) == Qt.CheckState.Checked
    assert messages.FILTER_ZERO_COUNT_TIP in ghost.toolTip(0)
    assert dialog.criteria() == selected  # the dialog reproduces the selection it was given
    check(ghost, False)
    assert dialog.criteria() == DocumentFilter.of([G1], [AttributeCondition(TEXT, frozenset({"otro"}), False)])
    check(item_of(dialog, "otro"), False)
    assert dialog.criteria() == DocumentFilter(frozenset({G1}))  # an attribute with nothing checked has no condition


def test_the_initial_checks_follow_the_current_filter_and_ignore_unknown_ids(qapp: QApplication) -> None:
    selected = DocumentFilter.of([G2, UNKNOWN_GROUP], [AttributeCondition(FLAG, frozenset({"true"}), True)])
    dialog = make(selected)
    assert item_of(dialog, "\u00c1rea").checkState(0) == Qt.CheckState.Checked
    assert item_of(dialog, "Norte").checkState(0) == Qt.CheckState.Unchecked
    assert dialog.criteria().group_ids == frozenset({G2})  # a group the options do not know is not invented
    assert dialog.criteria().condition_for(FLAG) == selected.condition_for(FLAG)


def test_clear_all_unchecks_everything_and_apply_cancel_reject_and_accept(qapp: QApplication) -> None:
    dialog = make(DocumentFilter.of([G1], [AttributeCondition(FLAG, frozenset({"true"}), True)]))
    assert not dialog.criteria().is_empty
    dialog.clear_button.click()
    assert dialog.criteria().is_empty and dialog.isHidden()  # clearing does not close the dialog
    check(item_of(dialog, "Norte"))
    texts = [b.text() for b in dialog.buttons.buttons()]
    assert set(texts) == {messages.FILTER_APPLY, messages.FILTER_CANCEL, messages.FILTER_CLEAR_ALL}
    dialog.show()
    dialog.apply_button.click()
    assert dialog.result() == dialog.DialogCode.Accepted and dialog.criteria().group_ids == frozenset({G1})
    other = make()
    other.show()
    next(b for b in other.buttons.buttons() if b.text() == messages.FILTER_CANCEL).click()
    assert other.result() == other.DialogCode.Rejected


def test_the_dialog_works_from_the_keyboard(qapp: QApplication) -> None:
    dialog = make()
    dialog.show()
    qapp.processEvents()
    tree = dialog.tree
    tree.setFocus()
    first = tree.currentItem()
    assert first is not None and first.text(0) == "\u00c1rea (4)"  # the first choice
    QTest.keyClick(tree, Qt.Key.Key_Space)  # Space checks the current choice
    assert dialog.criteria().group_ids == frozenset({G2})
    QTest.keyClick(tree, Qt.Key.Key_Down)
    QTest.keyClick(tree, Qt.Key.Key_Space)
    assert dialog.criteria().group_ids == frozenset({G1, G2})
    QTest.keyClick(tree, Qt.Key.Key_Space)  # and again: unchecked
    assert dialog.criteria().group_ids == frozenset({G2})
    seen: list[str] = []
    for _ in range(40):  # arrows never stop on a heading: headings are neither selectable nor checkable
        QTest.keyClick(tree, Qt.Key.Key_Down)
        current = tree.currentItem()
        assert current is not None
        seen.append(current.text(0))
        if current.data(0, Qt.ItemDataRole.UserRole) is None and current.parent() is not None:
            raise AssertionError("a hint row was selected")
    assert tree.focusPolicy() != Qt.FocusPolicy.NoFocus and tree.accessibleName() == messages.FILTER_CHOICES_ACCESSIBLE
    order = [dialog.focusWidget()]
    QTest.keyClick(dialog, Qt.Key.Key_Tab)
    order.append(dialog.focusWidget())
    assert order[0] is tree and order[1] is not tree  # Tab leaves the list for the buttons
    dialog.close()


def test_long_names_are_elided_in_the_list_but_whole_in_the_tooltip(qapp: QApplication) -> None:
    long_name = "Municipio de la regi\u00f3n norte \u2014 muestra \U0001f469\u200d\U0001f4bb cafe\u0301 " * 4
    dialog = DocumentFilterDialog(
        None,
        DocumentFilterOptions(1, (GroupChoice(G1, long_name, 1),), ()),
        EMPTY_FILTER,
    )
    item = item_of(dialog, "Municipio")
    assert item.toolTip(0) == long_name
    assert dialog.tree.textElideMode() == Qt.TextElideMode.ElideRight
    assert dialog.tree.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff


def test_look_alike_texts_differ_in_their_label_even_when_the_difference_is_late_in_a_long_text(
    qapp: QApplication,
) -> None:
    """Found by the native smoke: listing only the first code points left NFC and NFD 'Educaci\u00f3n' with the same
    label. The label names the special code points with their position, wherever they are."""
    nfc = "Educaci\u00f3n del hogar de la regi\u00f3n norte"
    nfd = unicodedata.normalize("NFD", nfc)
    chosen = DocumentFilterOptions(
        4, (), (AttributeChoices(TEXT, "Sector", AttributeType.TEXT, (ValueChoice(nfc, 2), ValueChoice(nfd, 2)), 0),)
    )
    labels = DocumentFilterDialog(None, chosen, EMPTY_FILTER).labels()
    texts = [t for t in labels if t.startswith("Educaci")]
    assert len(texts) == 2 and texts[0] != texts[1]
    assert any("U+00F3@8" in t for t in texts) and any("U+0301@9" in t for t in texts)
    assert messages.codepoints_text("abc") == "3 car." and messages.codepoints_text("a b") == "U+0020@2; 3 car."
    many = messages.codepoints_text("\u00e1" * 20)
    assert many.endswith("\u2026; 20 car.") and many.count("U+00E1") == 6
