"""The UTF-16 / code-point bridge between the text widget and stored anchors (UNICODE_CONTRACT §3; Stage 5.3).

``DisplayedDocument.show(view, revision)`` puts a revision's canonical text into a read-only ``QPlainTextEdit`` and
binds the view to that exact revision (document id, revision id, text hash) through ``text.positions.PositionMap``.

**Faithfulness check.** Qt stores a document as blocks; ``QTextDocument.toRawText()`` returns their text joined by
U+2029 (paragraph separator), keeping every other character as it is (``toPlainText()`` would turn U+00A0 into a
space and U+2028/U+2029 into LF, so it is never used). The raw text must equal the canonical text with each LF
replaced by U+2029, and nothing else: that one-to-one, one-unit-for-one-unit substitution is the only documented
difference, so widget positions and canonical UTF-16 positions coincide. Any other difference (a substituted,
dropped or added character) makes mapping ambiguous: quotation creation is disabled for that document and a
content-free diagnostic is given (``problem``).

**Selections.** ``selection()`` reads ``selectionStart()``/``selectionEnd()`` (UTF-16 units; their order is fixed,
so a backwards selection is the same range) and converts them with ``PositionMap.range_to_cp``, which rejects
positions inside a surrogate pair and out of range; an empty selection is refused. The result is a ``CpRange`` bound
to the revision id and text hash: never a bare integer pair. Before converting, the binding must still be the view's
current one and the view must still show the bound text (a stale binding after a document switch is refused). The
quotation snapshot is taken from the stored canonical text by the application layer, never from
``QTextCursor.selectedText()``. Split grapheme clusters are reported by the application command; the selection is
never moved or snapped.
"""

from dataclasses import dataclass
from typing import Final

from PySide6.QtWidgets import QPlainTextEdit

from aspicioqda.app.queries import RevisionText
from aspicioqda.domain.ids import DocumentId, RevisionId
from aspicioqda.domain.offsets import CpRange, InvalidRangeError, U16Range, Utf16Unit
from aspicioqda.text.errors import PositionError
from aspicioqda.text.positions import PositionMap

PARAGRAPH_SEPARATOR: Final = "\u2029"


class SelectionRefused(Exception):
    """A selection that cannot become an anchor. ``reason`` is a stable, content-free token."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def expected_raw_text(canonical: str) -> str:
    """What ``QTextDocument.toRawText()`` must return for a faithful display of ``canonical``."""
    return canonical.replace("\n", PARAGRAPH_SEPARATOR)


@dataclass(frozen=True, slots=True, eq=False)
class DisplayedDocument:
    """One revision shown in one view. Identity matters: a newer binding makes older selections stale."""

    document_id: DocumentId
    revision_id: RevisionId
    text_sha256: str
    position_map: PositionMap
    faithful: bool
    problem: str | None

    @classmethod
    def show(cls, view: QPlainTextEdit, revision: RevisionText) -> DisplayedDocument:
        view.setReadOnly(True)
        view.setPlainText(revision.text)
        faithful = view.document().toRawText() == expected_raw_text(revision.text)
        binding = cls(
            revision.document_id,
            revision.revision_id,
            revision.text_sha256,
            PositionMap(revision.text, revision.revision_id),
            faithful,
            None if faithful else "display_differs_from_canonical_text",
        )
        view.setProperty("aspicioqda_binding", id(binding))
        return binding

    def is_current(self, view: QPlainTextEdit) -> bool:
        return bool(view.property("aspicioqda_binding") == id(self))

    def selection(self, view: QPlainTextEdit) -> CpRange:
        """The view's selection as a code-point anchor of this revision (see the module docstring)."""
        if not self.is_current(view):
            raise SelectionRefused("stale_binding")
        if not self.faithful:
            raise SelectionRefused("display_differs_from_canonical_text")
        cursor = view.textCursor()
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        if start == end:
            raise SelectionRefused("empty_selection")
        if view.document().characterCount() - 1 != self.position_map.u16_length:
            raise SelectionRefused("display_differs_from_canonical_text")
        try:
            return self.position_map.range_to_cp(U16Range(self.revision_id, Utf16Unit(start), Utf16Unit(end)))
        except PositionError as exc:
            raise SelectionRefused(type(exc).__name__) from None
        except InvalidRangeError:
            raise SelectionRefused("invalid_range") from None
