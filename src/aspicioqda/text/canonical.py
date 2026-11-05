"""Canonical text, produced once at import (ADR-003, UNICODE_CONTRACT §2).

Procedure, and nothing else:

1. reject input larger than the byte limit, before decoding;
2. strict UTF-8 decode (invalid input is rejected with the offset of its first invalid byte);
3. reject U+0000;
4. remove one UTF-8 BOM at the very start and record it (U+FEFF anywhere else is ordinary text);
5. convert CRLF and lone CR to LF and record the original line-ending style;
6. reject text longer than the code-point limit.

No Unicode normalization, no trimming, no change to a final newline. Every other code point, including NFD
sequences, compatibility characters, U+2028/U+2029, NEL, FF, VT, TAB and NBSP, is kept exactly.
"""

import unicodedata
from dataclasses import dataclass
from typing import Literal

from aspicioqda.text.errors import InputTooLargeError, InvalidUtf8Error, NulCharacterError
from aspicioqda.text.hashing import sha256_bytes, sha256_text
from aspicioqda.text.limits import TextLimits

type EolStyle = Literal["LF", "CRLF", "CR", "mixed", "none"]

BOM = "\ufeff"
#: Unicode data version of the runtime, used for ``nfc_stable`` of new imports only (UNICODE_CONTRACT 2a: the flag is
#: informational, drives export warnings, and a stored flag is never recomputed). Unicode 17.0.0 on Python 3.15.
UNICODE_DATA_VERSION: str = unicodedata.unidata_version


@dataclass(frozen=True, slots=True)
class CanonicalText:
    """The result of canonicalizing one imported file."""

    text: str
    text_sha256: str
    cp_length: int
    original_sha256: str
    original_size: int
    had_bom: bool
    eol_style: EolStyle
    nfc_stable: bool

    @property
    def leading_feff_risk(self) -> bool:
        """The canonical text itself begins with U+FEFF (the input began with two BOMs; only one was removed).

        Written out as UTF-8, such text is indistinguishable from a BOM, so a consumer may drop that character and
        shift every position by one. For import reports and export warnings only; the text is never changed.
        """
        return self.text.startswith(BOM)


def eol_style(text: str) -> EolStyle:
    """Classify the line endings of decoded, BOM-less text before conversion."""
    crlf = text.count("\r\n")
    lone_cr = text.count("\r") - crlf
    lone_lf = text.count("\n") - crlf
    counts: tuple[tuple[EolStyle, int], ...] = (("CRLF", crlf), ("CR", lone_cr), ("LF", lone_lf))
    kinds = [kind for kind, n in counts if n]
    if not kinds:
        return "none"
    return kinds[0] if len(kinds) == 1 else "mixed"


def canonicalize(data: bytes, limits: TextLimits) -> CanonicalText:
    """Turn imported file bytes into canonical text, or raise an ``UnsupportedTextError``."""
    if len(data) > limits.max_input_bytes:
        raise InputTooLargeError(len(data), limits.max_input_bytes, "bytes")
    try:
        decoded = data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise InvalidUtf8Error(exc.start, exc.reason) from None
    if "\x00" in decoded:
        raise NulCharacterError(data.index(b"\x00"))
    had_bom = decoded.startswith(BOM)
    if had_bom:
        decoded = decoded[1:]
    style = eol_style(decoded)
    text = decoded.replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > limits.max_code_points:
        raise InputTooLargeError(len(text), limits.max_code_points, "code points")
    return CanonicalText(
        text=text,
        text_sha256=sha256_text(text),
        cp_length=len(text),
        original_sha256=sha256_bytes(data),
        original_size=len(data),
        had_bom=had_bom,
        eol_style=style,
        nfc_stable=unicodedata.is_normalized("NFC", text),
    )
