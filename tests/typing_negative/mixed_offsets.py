"""Deliberately ill-typed code. tests/meta/test_typing_negative.py asserts that mypy reports exactly the
errors marked ``# expect-error: <code>``. Excluded from the normal type check; never imported."""

from aspicioqda.domain.ids import DocumentId, RevisionId
from aspicioqda.domain.offsets import CodePoint, CpRange, U16Range, Utf16Unit

REV = RevisionId("0f8fad5b-d9cb-469f-a165-70867728950e")
HASH = "0" * 64


def needs_code_point(position: CodePoint) -> None: ...


needs_code_point(Utf16Unit(3))  # expect-error: arg-type
CpRange(REV, HASH, Utf16Unit(0), CodePoint(5))  # expect-error: arg-type
CpRange(REV, HASH, 0, 5)  # expect-error: arg-type
U16Range(REV, CodePoint(0), Utf16Unit(2))  # expect-error: arg-type
CpRange(DocumentId(REV), HASH, CodePoint(0), CodePoint(5))  # expect-error: arg-type
