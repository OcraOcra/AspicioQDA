"""The UTF-16 / code-point bridge on a real QPlainTextEdit (offscreen). Synthetic texts only."""

import hashlib

import pytest
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPlainTextEdit

from aspicioqda.app.queries import RevisionText
from aspicioqda.domain.ids import DocumentId, RevisionId, new_id
from aspicioqda.domain.offsets import CpRange
from aspicioqda.ui.text_bridge import DisplayedDocument, SelectionRefused, expected_raw_text


def revision(text: str) -> RevisionText:
    digest = hashlib.sha256(text.encode()).hexdigest()
    return RevisionText(
        DocumentId(new_id()), RevisionId(new_id()), 1, text, digest, len(text), digest, False, "LF", True
    )


def select(view: QPlainTextEdit, anchor: int, position: int) -> None:
    cursor = view.textCursor()
    cursor.setPosition(anchor)
    cursor.setPosition(position, QTextCursor.MoveMode.KeepAnchor)
    view.setTextCursor(cursor)


def shown(qapp: QApplication, text: str) -> tuple[QPlainTextEdit, DisplayedDocument, RevisionText]:
    view = QPlainTextEdit()
    rev = revision(text)
    return view, DisplayedDocument.show(view, rev), rev


def anchor_of(binding: DisplayedDocument, view: QPlainTextEdit) -> tuple[int, int]:
    anchor = binding.selection(view)
    assert isinstance(anchor, CpRange) and anchor.revision_id == binding.revision_id
    assert anchor.text_sha256 == binding.text_sha256
    return int(anchor.start), int(anchor.end)


def test_a_selection_across_paragraphs_maps_to_exact_code_points(qapp: QApplication) -> None:
    view, binding, rev = shown(qapp, "uno\ndos\ntres\n")
    assert binding.faithful and view.document().toRawText() == expected_raw_text(rev.text)
    select(view, 2, 9)
    assert anchor_of(binding, view) == (2, 9) and rev.text[2:9] == "o\ndos\nt"


def test_a_backwards_selection_is_the_same_range(qapp: QApplication) -> None:
    view, binding, _rev = shown(qapp, "abcdef")
    select(view, 5, 1)
    assert anchor_of(binding, view) == (1, 5)


def test_astral_characters_count_as_one_code_point(qapp: QApplication) -> None:
    view, binding, rev = shown(qapp, "a\U0001f6b2b\U0001f600c")  # UTF-16: a 0, bike 1-2, b 3, grin 4-5, c 6
    select(view, 1, 6)
    assert anchor_of(binding, view) == (1, 4) and rev.text[1:4] == "\U0001f6b2b\U0001f600"


def test_a_position_inside_a_surrogate_pair_is_refused(qapp: QApplication) -> None:
    view, binding, _rev = shown(qapp, "a\U0001f6b2b")

    class Cursor:
        def selectionStart(self) -> int:
            return 0

        def selectionEnd(self) -> int:
            return 2  # between the two UTF-16 units of the bike

    view.textCursor = Cursor  # type: ignore[assignment,method-assign]
    with pytest.raises(SelectionRefused) as caught:
        binding.selection(view)
    assert caught.value.reason == "SurrogateInteriorError"


def test_a_split_grapheme_is_never_snapped(qapp: QApplication) -> None:
    view, binding, rev = shown(qapp, "ce\u0301x")  # e + combining acute
    select(view, 0, 2)  # ends between "e" and its accent
    assert anchor_of(binding, view) == (0, 2) and rev.text[0:2] == "ce"


@pytest.mark.parametrize(
    "text",
    [
        "l\u00ednea\u2028separada",
        "p\u00e1rrafo\u2029otro",
        "no\u00a0separable",
        "lf\nnormalizado\n",
        "\ttab\x0bvt\x0cff",
    ],
    ids=["U+2028", "U+2029", "U+00A0", "LF", "controls"],
)
def test_separators_and_special_spaces_are_displayed_faithfully(qapp: QApplication, text: str) -> None:
    view, binding, _rev = shown(qapp, text)
    assert binding.faithful and view.document().toRawText() == expected_raw_text(text)
    select(view, 1, len(text) - 1)
    assert anchor_of(binding, view) == (1, len(text) - 1)  # no astral characters: one unit per code point


def test_a_display_that_differs_from_the_canonical_text_disables_quotations(qapp: QApplication) -> None:
    view, binding, _rev = shown(qapp, "\ufeffempieza con U+FEFF")  # Qt drops a leading U+FEFF when displaying
    assert not binding.faithful and binding.problem == "display_differs_from_canonical_text"
    select(view, 0, 3)
    with pytest.raises(SelectionRefused) as caught:
        binding.selection(view)
    assert caught.value.reason == "display_differs_from_canonical_text"


def test_empty_and_stale_selections_are_refused(qapp: QApplication) -> None:
    view, first, _rev = shown(qapp, "primer documento")
    select(view, 3, 3)
    with pytest.raises(SelectionRefused) as empty:
        first.selection(view)
    assert empty.value.reason == "empty_selection"
    second = DisplayedDocument.show(view, revision("segundo documento"))
    select(view, 0, 5)
    with pytest.raises(SelectionRefused) as stale:
        first.selection(view)  # bound to the document shown before
    assert stale.value.reason == "stale_binding"
    assert anchor_of(second, view) == (0, 5)


def test_the_text_view_is_read_only(qapp: QApplication) -> None:
    view, _binding, rev = shown(qapp, "texto fijo")
    view.show()
    view.setFocus()
    QTest.keyClicks(view, "xyz")
    assert view.isReadOnly() and view.toPlainText() == rev.text
    view.close()
