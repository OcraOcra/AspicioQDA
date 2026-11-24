"""Stage A9.3e: exact Unicode clipboard fidelity of the two context-reading surfaces (synthetic data only).

Qt's own ``text/plain`` for a selection turns U+00A0 into a space and U+2028/U+2029 into LF although the document holds
them exactly. ``context_preview._TextArea`` (the body of the overview ``ContextPreview.body`` and of the expanded
dialog's ``ContextDialog.reader.body``, one shared implementation) keeps the ``QMimeData`` Qt creates and replaces only
its ``text/plain`` with the exact slice of the bound source. Pinned here:

* the defect is real in the stock widget (a characterisation, so a Qt change is noticed), and absent in ours;
* exact code points (direct equality and SHA-256 of the UTF-16LE bytes) for a broad Unicode corpus, in both surfaces;
* UTF-16 cursor positions around astral characters and combining sequences, never rounded or normalised;
* Ctrl+C, Ctrl+Insert and the context-menu entry reach the same override; repeated copies, rebinding, a cleared
  selection, rapid selection changes, closing and destroying the dialog;
* the stock HTML, Markdown and ODF formats are kept byte for byte; only ``text/plain`` differs;
* anything that cannot be proved exact fails closed: the clipboard is cleared (never the stale value, never Qt's
  converted text), with a content-free token in ``copy_refusal``.

The oracle for positions is independent of ``PositionMap``: the UTF-16LE encoding of the prefix. Tests that write the
system clipboard run only on the offscreen platform (its clipboard is private to the process); on the native platform
they are skipped unless ``ASPICIOQDA_A93E_NATIVE_CLIPBOARD=1``, so a person's clipboard is never overwritten by a
test run. Tests that call ``createMimeDataFromSelection`` directly never touch it.
"""

from __future__ import annotations

import hashlib
import os
import random
import re
from collections.abc import Iterator

import pytest
import shiboken6
from PySide6.QtCore import QEvent, QMimeData, Qt
from PySide6.QtGui import QGuiApplication, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPlainTextEdit
from tests.ui.test_ui_a93c2a_context_preview import make_context

from aspicioqda.text.positions import PositionMap
from aspicioqda.ui import context_preview as cp
from aspicioqda.ui.context_dialog import ContextDialog
from aspicioqda.ui.context_preview import ContextPreview, ContextPreviewState, _TextArea

NBSP = "\xa0"
LS, PS = "\u2028", "\u2029"
ASTRAL = "\U0001f600"
ZWJ_FAMILY = "\U0001f468\u200d\U0001f469\u200d\U0001f467"
THUMB_MEDIUM = "\U0001f44d\U0001f3fd"  # emoji with a skin-tone modifier
FLAGS = "\U0001f1ea\U0001f1f8\U0001f1e8\U0001f1f7"  # ES, CR regional indicators
NFC, NFD = "caf\xe9", "cafe\u0301"
TOKEN = re.compile(r"^[A-Za-z_]+$")

#: ``(identifier, text)``: the corpus copied whole through both surfaces. Each is shown as before + quotation + after.
CORPUS = [
    ("ascii", "The quick brown fox, 0123456789."),
    ("spanish", "\xbfD\xf3nde est\xe1 la se\xf1ora Mu\xf1oz? \xa1Aqu\xed!"),
    ("nbsp", f"a{NBSP}b{NBSP}{NBSP}c{NBSP}"),
    ("line-separator", f"uno{LS}dos{LS}"),
    ("paragraph-separator", f"uno{PS}dos"),
    ("separators-and-lf", f"a{LS}b{PS}c\nd{NBSP}e"),
    ("nfc", NFC + " " + NFC),
    ("nfd", NFD + " " + NFD),
    ("nfc-and-nfd", NFC + NFD),
    ("astral", f"x{ASTRAL}y{ASTRAL}{ASTRAL}z"),
    ("emoji-modifier", f"a{THUMB_MEDIUM}b"),
    ("zwj", f"a{ZWJ_FAMILY}b"),
    ("regional-indicators", f"a{FLAGS}b"),
    (
        "mixed-scripts",
        "Latin "
        + chr(0x391)
        + chr(0x3B2)
        + " "
        + chr(0x4E2D)
        + chr(0x6587)
        + " "
        + chr(0x645)
        + chr(0x631)
        + chr(0x62D)
        + " "
        + chr(0x5E9)
        + chr(0x5DC)
        + chr(0x5D5)
        + chr(0x5DD)
        + " "
        + chr(0xE44),
    ),
    ("leading-trailing-space", "  \t lead and trail \t  "),
    ("repeated-spaces-tabs", "a    b\t\t\tc \t \td"),
    ("lf", "one\ntwo\n\nthree\n"),
    ("everything", f"{NBSP}{LS}{PS}\n{ASTRAL}{ZWJ_FAMILY}{NFD}{FLAGS}\t  {NFC}"),
]


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-16-le", "surrogatepass")).hexdigest()


def u16(text: str, cp_index: int) -> int:
    """The UTF-16 position of code-point index ``cp_index`` of ``text`` (an oracle independent of ``PositionMap``)."""
    return len(text[:cp_index].encode("utf-16-le", "surrogatepass")) // 2


def select(body: QPlainTextEdit, start: int, end: int) -> None:
    """Select UTF-16 positions ``start``..``end`` (``end < start`` selects backwards)."""
    cursor = QTextCursor(body.document())
    cursor.setPosition(start)
    cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
    body.setTextCursor(cursor)


def select_all(body: QPlainTextEdit) -> None:
    select(body, 0, body.document().characterCount() - 1)


def stock_mime(body: _TextArea) -> QMimeData:
    """What Qt alone would put on the clipboard (the base class implementation, bypassing the override)."""
    return QPlainTextEdit.createMimeDataFromSelection(body)


def release(mime: QMimeData | None) -> None:
    """Free a MIME object that was created by a direct call and never reached the clipboard."""
    if mime is not None and shiboken6.isValid(mime):
        shiboken6.delete(mime)


_ALIVE: list[ContextPreview] = []  # a preview owns its body: ``preview_of(...).body`` must not outlive its parent


@pytest.fixture(autouse=True)
def _release_previews() -> Iterator[None]:
    yield
    _ALIVE.clear()


def preview_of(before: str, quotation: str, after: str) -> ContextPreview:
    preview = ContextPreview()
    _ALIVE.append(preview)
    preview.show_context(make_context(before, quotation, after), "Doc", can_navigate=False)
    assert preview.state is ContextPreviewState.CONTEXT
    return preview


def split3(text: str) -> tuple[str, str, str]:
    third = len(text) // 3
    return text[:third], text[third : 2 * third], text[2 * third :]


@pytest.fixture
def clipboard(qapp: QApplication) -> Iterator[object]:
    """The system clipboard, only where a test may write it (see the module docstring)."""
    if qapp.platformName() != "offscreen" and os.environ.get("ASPICIOQDA_A93E_NATIVE_CLIPBOARD") != "1":
        pytest.skip("writes the system clipboard: offscreen only unless ASPICIOQDA_A93E_NATIVE_CLIPBOARD=1")
    board = QGuiApplication.clipboard()
    board.clear()
    yield board
    board.clear()


def clipboard_text() -> str:
    mime = QGuiApplication.clipboard().mimeData()
    return "" if mime is None else mime.text()


def drain(qapp: QApplication) -> None:
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()


# --- the defect and the fix ----------------------------------------------------------------------------------------


def test_stock_qt_loses_nbsp_and_separators_in_plain_text(qapp: QApplication) -> None:
    """Characterisation of the defect (Qt 6.12): the stock ``text/plain`` is lossy, the document and HTML are not."""
    stock = QPlainTextEdit()
    QTextCursor(stock.document()).insertText(f"a{NBSP}b{LS}c{PS}d")
    stock.selectAll()
    assert stock.document().toRawText() == f"a{NBSP}b{LS}c{PS}d"  # the document is exact
    mime = QPlainTextEdit.createMimeDataFromSelection(stock)
    try:
        assert mime.text() == "a b\nc\nd"  # NBSP -> space, U+2028 and U+2029 -> LF
        assert NBSP in mime.html()  # the rich representation keeps it
    finally:
        release(mime)


def test_overview_copy_keeps_nbsp_and_separators(qapp: QApplication) -> None:
    source = f"a{NBSP}b{LS}c{PS}d"
    preview = preview_of("", source, "")
    select_all(preview.body)
    mime = preview.body.createMimeDataFromSelection()
    try:
        assert mime is not None
        assert mime.text() == source
        assert preview.body.copy_refusal is None
    finally:
        release(mime)


# --- Unicode corpus, both surfaces ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("name", "text"), CORPUS, ids=[name for name, _ in CORPUS])
def test_whole_selection_is_the_exact_source_in_both_surfaces(qapp: QApplication, name: str, text: str) -> None:
    before, quotation, after = split3(text)
    # cut only between code points that are not LF-adjacent surprises: any cut is legal, the contract is the source
    context = make_context(before, quotation, after)
    source = before + quotation + after
    assert source == text
    overview = ContextPreview()
    overview.show_context(context, "Doc", can_navigate=False)
    dialog = ContextDialog(None, context, "Doc", can_navigate=False)
    try:
        for body in (overview.body, dialog.reader.body):
            select_all(body)
            mime = body.createMimeDataFromSelection()
            try:
                assert mime is not None, body.copy_refusal
                got = mime.text()
                assert [hex(ord(c)) for c in got] == [hex(ord(c)) for c in source]
                assert got == source
                assert sha(got) == sha(source)
            finally:
                release(mime)
    finally:
        dialog.deleteLater()
        drain(qapp)


def test_empty_text_and_empty_selection_offer_nothing(qapp: QApplication) -> None:
    empty = _TextArea()  # a context never has an empty quotation (CpRange), but the widget must still refuse
    empty.bind_source("")
    select_all(empty)
    assert empty.createMimeDataFromSelection() is None
    assert empty.copy_refusal == "empty_selection"
    assert empty.exact_selection() is None
    filled = preview_of("ab", "c", "de")
    select(filled.body, 2, 2)
    assert filled.body.createMimeDataFromSelection() is None
    assert filled.body.copy_refusal == "empty_selection"


def test_very_long_text_and_boundaries(qapp: QApplication) -> None:
    unit = f"L\xednea con{NBSP}NBSP, {ASTRAL} y {NFD}{LS}x\n"
    text = unit * 6000  # about 200 000 code points
    before, quotation, after = split3(text)
    preview = preview_of(before, quotation, after)
    assert preview.state is ContextPreviewState.CONTEXT
    total = preview.body.document().characterCount() - 1
    for start, end in ((0, total), (0, 1), (total - 1, total), (total // 2, total // 2 + 3 * len(unit))):
        select(preview.body, start, end)
        mime = preview.body.createMimeDataFromSelection()
        try:
            assert mime is not None, (start, end, preview.body.copy_refusal)
            assert mime.text() == text[_cp_at(text, start) : _cp_at(text, end)]
        finally:
            release(mime)


def _cp_at(text: str, u16_position: int) -> int:
    """The code-point index of a UTF-16 position that is not inside a surrogate pair (the test's own oracle)."""
    units = 0
    for index, char in enumerate(text):
        if units == u16_position:
            return index
        units += 2 if ord(char) > 0xFFFF else 1
    assert units == u16_position
    return len(text)


# --- UTF-16 mapping ------------------------------------------------------------------------------------------------


def test_positions_around_astral_characters(qapp: QApplication) -> None:
    source = f"ab{ASTRAL}cd{ASTRAL}{ASTRAL}ef"
    preview = preview_of("", source, "")
    body = preview.body
    cases = {
        "before an astral": (0, 2),
        "after an astral": (4, 6),  # c, d
        "containing an astral": (1, 5),
        "multiple astrals": (2, 10),
        "only an astral": (2, 4),
        "adjacent astrals": (6, 10),
        "to the end": (8, 12),
    }
    for label, (start, end) in cases.items():
        select(body, start, end)
        mime = body.createMimeDataFromSelection()
        try:
            assert mime is not None, label
            assert mime.text() == source[_cp_at(source, start) : _cp_at(source, end)], label
        finally:
            release(mime)
    # a backwards selection is the same range
    select(body, 10, 2)
    mime = body.createMimeDataFromSelection()
    try:
        assert mime is not None
        assert mime.text() == source[2:7]
    finally:
        release(mime)


def test_a_position_inside_a_surrogate_pair_is_refused_not_rounded(qapp: QApplication) -> None:
    source = f"ab{ASTRAL}cd"
    body = preview_of("", source, "").body
    for start, end in ((0, 3), (3, 5), (3, 4)):  # 3 is the middle of the pair at 2..4
        select(body, start, end)
        assert body.createMimeDataFromSelection() is None, (start, end)
        assert body.copy_refusal == "SurrogateInteriorError"
        assert TOKEN.match(body.copy_refusal)
    select(body, 0, 2)  # the next valid selection works again and clears the refusal
    mime = body.createMimeDataFromSelection()
    try:
        assert mime is not None
        assert mime.text() == "ab"
        assert body.copy_refusal is None
    finally:
        release(mime)


def test_combining_sequences_and_grapheme_interiors_are_neither_snapped_nor_normalised(qapp: QApplication) -> None:
    source = f"x{NFD}y{NFC}z"  # x c a f e U+0301 y c a f U+00E9 z
    body = preview_of("", source, "").body
    cases = {
        "e only (grapheme interior: before the combining mark)": (4, 5, "e"),
        "the combining mark only": (5, 6, "\u0301"),
        "whole NFD": (1, 6, NFD),
        "whole NFC": (7, 11, NFC),
        "across both": (1, 11, NFD + "y" + NFC),
    }
    for label, (start, end, expected) in cases.items():
        select(body, start, end)
        mime = body.createMimeDataFromSelection()
        try:
            assert mime is not None, label
            assert mime.text() == expected, label
            assert [hex(ord(c)) for c in mime.text()] == [hex(ord(c)) for c in expected], label
        finally:
            release(mime)


def test_rapid_selection_changes_always_match_the_oracle(qapp: QApplication) -> None:
    source = f"a{NBSP}\xe9{ASTRAL}b{LS}{NFD}{ZWJ_FAMILY}{PS}{FLAGS}\nc{THUMB_MEDIUM}d"
    body = preview_of("", source, "").body
    total = len(source.encode("utf-16-le")) // 2
    interiors = {u16(source, i) + 1 for i, c in enumerate(source) if ord(c) > 0xFFFF}
    rng = random.Random(20260419)
    for _ in range(400):
        start, end = rng.randrange(total + 1), rng.randrange(total + 1)
        if start == end:
            continue
        select(body, start, end)
        mime = body.createMimeDataFromSelection()
        try:
            if start in interiors or end in interiors:
                assert mime is None, (start, end)
                assert body.copy_refusal == "SurrogateInteriorError"
            else:
                low, high = sorted((start, end))
                assert mime is not None, (start, end, body.copy_refusal)
                assert mime.text() == source[_cp_at(source, low) : _cp_at(source, high)], (start, end)
        finally:
            release(mime)


# --- copy paths ------------------------------------------------------------------------------------------------------


def _copy_by(path: str, body: _TextArea) -> None:
    if path == "ctrl+c":
        QTest.keyClick(body, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    elif path == "ctrl+insert":
        QTest.keyClick(body, Qt.Key.Key_Insert, Qt.KeyboardModifier.ControlModifier)
    elif path == "copy()":
        body.copy()
    else:
        menu = body.createStandardContextMenu()
        try:
            copy = [a for a in menu.actions() if a.text().replace("&", "").lower().startswith(("copy", "copiar"))]
            assert len(copy) == 1, [a.text() for a in menu.actions()]
            assert copy[0].isEnabled()
            copy[0].trigger()
        finally:
            menu.deleteLater()


@pytest.mark.parametrize("path", ["ctrl+c", "ctrl+insert", "context-menu", "copy()"])
@pytest.mark.parametrize("surface", ["overview", "dialog"])
def test_every_copy_path_puts_the_exact_text_on_the_clipboard(
    qapp: QApplication, clipboard: object, path: str, surface: str
) -> None:
    source = f"a{NBSP}b{LS}c{PS}d{ASTRAL}{NFD}\n{ZWJ_FAMILY}"
    context = make_context("", source, "")
    overview = ContextPreview()
    overview.show_context(context, "Doc", can_navigate=False)
    dialog = ContextDialog(None, context, "Doc", can_navigate=False)
    body = overview.body if surface == "overview" else dialog.reader.body
    try:
        body.show()
        body.setFocus()
        select_all(body)
        QGuiApplication.clipboard().setText("STALE")
        _copy_by(path, body)
        mime = QGuiApplication.clipboard().mimeData()
        assert mime is not None
        assert mime.text() == source, path
        assert sha(mime.text()) == sha(source)
        assert body.copy_refusal is None
        # the stock rich formats travelled with it
        assert {"text/plain", "text/html"} <= set(mime.formats())
        assert NBSP in mime.html()
    finally:
        dialog.deleteLater()
        drain(qapp)


def test_repeated_copies_and_rebinding(qapp: QApplication, clipboard: object) -> None:
    preview = ContextPreview()
    for round_number, source in enumerate((f"one{NBSP}", f"two{LS}{ASTRAL}", f"three\n{PS}")):
        preview.show_context(make_context("", source, ""), "Doc", can_navigate=False)
        select_all(preview.body)
        preview.body.copy()
        assert clipboard_text() == source, round_number
        preview.body.copy()  # the same selection again
        assert clipboard_text() == source
    # a new, different source never leaks the old selection's text
    preview.show_context(make_context("", "fresh", ""), "Doc", can_navigate=False)
    select(preview.body, 0, 2)
    preview.body.copy()
    assert clipboard_text() == "fr"


def test_copy_after_clearing_the_selection_changes_nothing(qapp: QApplication, clipboard: object) -> None:
    preview = preview_of("", f"a{NBSP}b", "")
    select_all(preview.body)
    preview.body.copy()
    assert clipboard_text() == f"a{NBSP}b"
    preview.body.setTextCursor(QTextCursor(preview.body.document()))  # no selection
    preview.body.copy()  # Qt itself does nothing without a selection: the clipboard keeps the earlier exact copy
    assert clipboard_text() == f"a{NBSP}b"
    assert preview.body.createMimeDataFromSelection() is None  # and a direct request is refused
    assert preview.body.copy_refusal == "empty_selection"


def test_closing_and_destroying_the_dialog_after_copying_keeps_the_exact_clipboard(
    qapp: QApplication, clipboard: object
) -> None:
    source = f"a{NBSP}b{LS}c{ASTRAL}"
    dialog = ContextDialog(None, make_context("", source, ""), "Doc", can_navigate=False)
    dialog.show()
    select_all(dialog.reader.body)
    dialog.reader.body.copy()
    dialog.close()
    dialog.deleteLater()
    drain(qapp)
    assert clipboard_text() == source
    # a second dialog after the first one is gone
    again = ContextDialog(None, make_context("", source[::-1], ""), "Doc", can_navigate=False)
    select_all(again.reader.body)
    again.reader.body.copy()
    again.deleteLater()
    drain(qapp)
    assert clipboard_text() == source[::-1]


# --- MIME compatibility ----------------------------------------------------------------------------------------------


def test_only_text_plain_differs_from_stock(qapp: QApplication) -> None:
    source = f"a{NBSP}b{LS}c{PS}d{ASTRAL}{NFD}\n  e\t"
    body = preview_of("", source, "").body
    select_all(body)
    stock = stock_mime(body)
    ours = body.createMimeDataFromSelection()
    try:
        assert ours is not None
        assert (
            set(ours.formats())
            == set(stock.formats())
            == {
                "text/plain",
                "text/html",
                "text/markdown",
                "application/vnd.oasis.opendocument.text",
            }
        )
        for fmt in set(stock.formats()) - {"text/plain"}:
            assert bytes(ours.data(fmt).data()) == bytes(stock.data(fmt).data()), fmt
        assert bytes(ours.data("text/plain").data()) != bytes(stock.data("text/plain").data())
        assert stock.text() != source  # the stock text is the lossy one
        assert ours.text() == source
        assert ours.html() == stock.html()
    finally:
        release(ours)
        release(stock)


def test_ascii_selection_is_identical_to_stock_in_every_format(qapp: QApplication) -> None:
    body = preview_of("", "plain ascii text", "").body
    select(body, 2, 9)
    stock = stock_mime(body)
    ours = body.createMimeDataFromSelection()
    try:
        assert ours is not None
        for fmt in stock.formats():
            assert bytes(ours.data(fmt).data()) == bytes(stock.data(fmt).data()), fmt
    finally:
        release(ours)
        release(stock)


# --- fail closed ----------------------------------------------------------------------------------------------------


def test_unbound_or_inconsistent_source_is_refused(qapp: QApplication) -> None:
    body = preview_of("", f"a{NBSP}b", "").body
    select_all(body)
    body.bind_source(None)
    assert body.createMimeDataFromSelection() is None
    assert body.copy_refusal == "no_source"
    body.bind_source("different text")  # a source that is not what the document holds
    select_all(body)
    assert body.createMimeDataFromSelection() is None
    assert body.copy_refusal == "display_differs_from_source"
    body.bind_source("lone \ud800 surrogate")  # not canonical text and not what the document holds
    assert body.createMimeDataFromSelection() is None
    assert body.copy_refusal == "display_differs_from_source"
    body.bind_source(f"a{NBSP}b")  # the true source restores exact copying
    select_all(body)
    mime = body.createMimeDataFromSelection()
    try:
        assert mime is not None and mime.text() == f"a{NBSP}b"
    finally:
        release(mime)


def test_a_failed_extraction_clears_the_clipboard_instead_of_leaving_stale_or_lossy_text(
    qapp: QApplication, clipboard: object
) -> None:
    body = preview_of("", f"a{NBSP}b{ASTRAL}c", "").body
    QGuiApplication.clipboard().setText("STALE")
    select(body, 0, 4)  # ends inside the surrogate pair (a, NBSP, b, high surrogate)
    body.copy()
    assert body.copy_refusal == "SurrogateInteriorError"
    assert clipboard_text() == ""  # neither "STALE" nor Qt's "a b"
    QGuiApplication.clipboard().setText("STALE")
    body.bind_source("other")
    select_all(body)
    body.copy()
    assert clipboard_text() == ""


def test_a_mime_that_cannot_be_made_exact_is_emptied(qapp: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    body = preview_of("", f"a{NBSP}b", "").body
    select_all(body)
    monkeypatch.setattr(QMimeData, "setText", lambda self, text: None)  # a Qt that ignored the replacement
    mime = body.createMimeDataFromSelection()
    try:
        assert body.copy_refusal == "mime_not_exact"
        assert mime is not None and mime.formats() == []  # emptied: the lossy text is not offered
        assert mime.text() == ""
    finally:
        release(mime)


def test_messages_replace_the_binding_so_no_old_research_text_can_be_copied(qapp: QApplication) -> None:
    preview = preview_of("", f"secret{NBSP}text", "")
    for show, expected in (
        (preview.show_loading, cp.LOADING_TEXT),
        (preview.show_empty, cp.EMPTY_TEXT),
        (lambda: preview.show_failure("Algo fall\xf3."), "Algo fall\xf3."),
    ):
        preview.show_context(make_context("", f"secret{NBSP}text", ""), "Doc", can_navigate=False)
        show()
        select_all(preview.body)
        mime = preview.body.createMimeDataFromSelection()
        try:
            assert mime is not None
            assert mime.text() == expected  # the fixed sentence itself is copied exactly
            assert "secret" not in mime.text()
        finally:
            release(mime)


def test_a_text_qt_cannot_hold_exactly_never_offers_a_copy_of_it(qapp: QApplication) -> None:
    for bad in ("one\r\ntwo", "lone\rcr", "\ufdd0marker"):
        preview = ContextPreview()
        preview.show_context(make_context("", bad, ""), "Doc", can_navigate=False)
        assert preview.state is ContextPreviewState.FAILURE, repr(bad)
        select_all(preview.body)
        mime = preview.body.createMimeDataFromSelection()
        try:
            assert mime is not None
            assert mime.text() == cp.NOT_EXACT_TEXT  # only the fixed sentence is there
            assert "one" not in mime.text() and "two" not in mime.text()
        finally:
            release(mime)


def test_refusal_tokens_are_content_free(qapp: QApplication) -> None:
    secret = f"very{NBSP}secret{ASTRAL}words"
    body = preview_of("", secret, "").body
    seen: set[str] = set()
    select(body, 0, 0)
    body.createMimeDataFromSelection()
    seen.add(str(body.copy_refusal))
    select(body, 0, 5 + 3)  # inside nothing: valid
    release(body.createMimeDataFromSelection())
    select(body, 0, u16(secret, secret.index(ASTRAL)) + 1)
    body.createMimeDataFromSelection()
    seen.add(str(body.copy_refusal))
    body.bind_source(None)
    body.createMimeDataFromSelection()
    seen.add(str(body.copy_refusal))
    assert seen == {"empty_selection", "SurrogateInteriorError", "no_source"}
    assert all(TOKEN.match(token) and "secret" not in token for token in seen)


def test_the_override_is_the_one_in_the_shared_text_area(qapp: QApplication) -> None:
    """One implementation serves both surfaces: the dialog's reader is a ``ContextPreview`` with the same body type."""
    dialog = ContextDialog(None, make_context(), "Doc", can_navigate=False)
    try:
        assert type(dialog.reader) is ContextPreview
        assert type(dialog.reader.body) is type(ContextPreview().body) is _TextArea
    finally:
        dialog.deleteLater()
        drain(qapp)


def test_showing_a_context_hashes_and_computes_nothing_until_a_copy(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The expanded dialog must not hash or recompute anything while opening (A9.3c2b3): the position map is lazy."""

    def forbidden(text: str) -> str:
        raise AssertionError("showing a context must not hash")

    monkeypatch.setattr("aspicioqda.text.positions.sha256_text", forbidden)
    context = make_context("", f"a{NBSP}b{ASTRAL}", "")
    preview = ContextPreview()
    preview.show_context(context, "Doc", can_navigate=False)
    dialog = ContextDialog(None, context, "Doc", can_navigate=False)
    try:
        assert preview.body._positions is None and dialog.reader.body._positions is None
    finally:
        dialog.deleteLater()
        drain(qapp)


def _built_map(body: _TextArea) -> PositionMap | None:
    return body._positions


def test_the_lazy_position_map_is_never_stale_across_rebinding(qapp: QApplication) -> None:
    """A map is built from the source bound *now*: rebinding or showing another context discards the old map, whatever
    the astral layout of the two sources (a stale map would shift every position after the first astral character)."""
    first = f"{ASTRAL}{ASTRAL}ab{NBSP}c"  # two astrals up front: the UTF-16 length is 2 more than the code points
    second = f"x{NBSP}{ASTRAL}y{LS}z{ASTRAL}"
    third = "plain ascii only"
    preview = ContextPreview()
    _ALIVE.append(preview)
    for round_number, source in enumerate((first, second, third, first, third, second)):
        preview.show_context(make_context("", source, ""), "Doc", can_navigate=False)
        assert preview.body._positions is None, round_number  # nothing carried over, nothing built yet
        units = len(source.encode("utf-16-le")) // 2
        # a copy of every valid single-boundary prefix and suffix, each checked against the independent oracle
        for cut in range(1, len(source)):
            position = u16(source, cut)
            for start, end in ((0, position), (position, units)):
                select(preview.body, start, end)
                mime = preview.body.createMimeDataFromSelection()
                try:
                    assert mime is not None, (round_number, start, end, preview.body.copy_refusal)
                    assert mime.text() == source[_cp_at(source, start) : _cp_at(source, end)], (
                        round_number,
                        start,
                        end,
                    )
                finally:
                    release(mime)
        built = _built_map(preview.body)  # built once, at the first copy, for this source
        assert built is not None and built.u16_length == units


def test_a_map_built_for_one_source_is_dropped_by_bind_source_and_by_message_states(qapp: QApplication) -> None:
    preview = preview_of("", f"{ASTRAL}{ASTRAL}abc", "")
    select_all(preview.body)
    release(preview.body.createMimeDataFromSelection())
    assert preview.body._positions is not None
    for show in (preview.show_loading, preview.show_empty, lambda: preview.show_failure("fallo")):
        show()
        assert preview.body._positions is None
    # the same body rebound to a different layout: a selection valid for the old map but not the new one is refused
    preview.show_context(make_context("", f"ab{ASTRAL}", ""), "Doc", can_navigate=False)
    select(preview.body, 0, 3)  # inside the pair at 2..4 of the *new* source
    assert preview.body.createMimeDataFromSelection() is None
    assert preview.body.copy_refusal == "SurrogateInteriorError"
    select(preview.body, 0, 4)
    mime = preview.body.createMimeDataFromSelection()
    try:
        assert mime is not None and mime.text() == f"ab{ASTRAL}"
    finally:
        release(mime)


def test_a_document_changed_after_binding_is_refused_not_mapped(qapp: QApplication) -> None:
    preview = preview_of("", f"a{NBSP}b{ASTRAL}", "")
    select_all(preview.body)
    release(preview.body.createMimeDataFromSelection())  # map built for the bound source
    preview.body.setPlainText(f"z{ASTRAL}{ASTRAL}")  # the document no longer holds what is bound
    select_all(preview.body)
    assert preview.body.createMimeDataFromSelection() is None
    assert preview.body.copy_refusal == "display_differs_from_source"
