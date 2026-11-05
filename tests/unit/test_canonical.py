"""ADR-003 canonicalization, tested from the specification (expected values written by hand, not from spike output)."""

import hashlib
import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from aspicioqda.text.canonical import CanonicalText, canonicalize, eol_style
from aspicioqda.text.errors import InputTooLargeError, InvalidUtf8Error, NulCharacterError, UnsupportedTextError
from aspicioqda.text.limits import TextLimits

LIMITS = TextLimits(max_input_bytes=1 << 20, max_code_points=1 << 20)
BOM_BYTES = b"\xef\xbb\xbf"
EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def canon(data: bytes) -> CanonicalText:
    return canonicalize(data, LIMITS)


# --- basic shape ---------------------------------------------------------------------------------------------------


def test_plain_text_is_unchanged_and_recorded() -> None:
    c = canon(b"Hola mundo.\nSegunda linea.\n")
    assert c.text == "Hola mundo.\nSegunda linea.\n"
    assert (c.had_bom, c.eol_style, c.nfc_stable, c.cp_length, c.original_size) == (False, "LF", True, 27, 27)


def test_empty_input() -> None:
    c = canon(b"")
    assert (c.text, c.cp_length, c.had_bom, c.eol_style, c.nfc_stable) == ("", 0, False, "none", True)
    assert c.text_sha256 == c.original_sha256 == EMPTY_SHA256


def test_result_is_immutable() -> None:
    c = canon(b"x")
    with pytest.raises(AttributeError):
        c.text = "y"  # type: ignore[misc]


# --- BOM -----------------------------------------------------------------------------------------------------------


def test_leading_bom_is_removed_and_recorded() -> None:
    c = canon(BOM_BYTES + b"abc")
    assert (c.text, c.had_bom, c.cp_length) == ("abc", True, 3)
    assert c.original_size == 6


def test_bom_only_input_gives_empty_text() -> None:
    c = canon(BOM_BYTES)
    assert (c.text, c.had_bom) == ("", True)
    assert c.text_sha256 == EMPTY_SHA256


def test_only_one_leading_bom_is_removed() -> None:
    assert canon(BOM_BYTES * 2 + b"a").text == "\ufeffa"


def test_feff_inside_text_is_kept() -> None:
    c = canon("a\ufeffb\ufeff".encode())
    assert (c.text, c.had_bom, c.cp_length) == ("a\ufeffb\ufeff", False, 4)


def test_bom_after_leading_whitespace_is_text() -> None:
    assert canon(b" " + BOM_BYTES).text == " \ufeff"


def test_leading_feff_risk_flags_a_remaining_initial_feff_without_changing_anything() -> None:
    double = canon(BOM_BYTES * 2 + b"a")
    assert double.leading_feff_risk
    assert (double.text, double.cp_length, double.had_bom) == ("\ufeffa", 2, True)
    assert double.text_sha256 == hashlib.sha256("\ufeffa".encode()).hexdigest()
    for raw in (BOM_BYTES + b"a", "a\ufeff".encode(), b"", BOM_BYTES):
        assert not canon(raw).leading_feff_risk


def test_utf16_bom_is_not_utf8() -> None:
    with pytest.raises(InvalidUtf8Error) as info:
        canon(b"\xff\xfea\x00")
    assert info.value.byte_offset == 0


# --- line endings --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "text", "style"),
    [
        (b"a\nb\n", "a\nb\n", "LF"),
        (b"a\r\nb\r\n", "a\nb\n", "CRLF"),
        (b"a\rb\r", "a\nb\n", "CR"),
        (b"a\r\nb\nc\r", "a\nb\nc\n", "mixed"),
        (b"a\r\nb\n", "a\nb\n", "mixed"),
        (b"a\r\r\nb", "a\n\nb", "mixed"),
        (b"a\n\r", "a\n\n", "mixed"),
        (b"abc", "abc", "none"),
        (b"\r\n", "\n", "CRLF"),
        (b"\r", "\n", "CR"),
        (b"a\r\n\r\n\r\nb", "a\n\n\nb", "CRLF"),
    ],
)
def test_line_endings(raw: bytes, text: str, style: str) -> None:
    c = canon(raw)
    assert (c.text, c.eol_style) == (text, style)


def test_final_newline_presence_is_preserved() -> None:
    assert canon(b"a\r\n").text == "a\n"
    assert canon(b"a").text == "a"
    assert canon(b"a\n\n").text == "a\n\n"


def test_eol_style_is_measured_after_bom_removal() -> None:
    assert canon(BOM_BYTES + b"a\r\nb").eol_style == "CRLF"


def test_no_trimming_of_whitespace() -> None:
    raw = "  \t indented \u00a0\n\n trailing  \t".encode()
    assert canon(raw).text == raw.decode()


@pytest.mark.parametrize(
    "char",
    ["\u2028", "\u2029", "\u0085", "\x0b", "\x0c", "\t", "\u00a0", "\u200b", "\u200d", "\u00ad", "\x7f"],
)
def test_other_separators_and_controls_are_kept(char: str) -> None:
    c = canon(f"a{char}b".encode())
    assert c.text == f"a{char}b"
    assert c.eol_style == "none"


# --- no normalization ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "nfc_stable"),
    [
        ("Cafe\u0301", False),  # NFD e + combining acute
        ("Caf\u00e9", True),  # NFC
        ("a\u0301\u0323\u0308", False),  # stacked marks in non-canonical order
        ("\u212b", False),  # ANGSTROM SIGN, NFC maps it to U+00C5
        ("\ufb01", True),  # fi ligature: compatibility, NFC leaves it
        ("\u1112\u1161\u11ab", False),  # conjoining Hangul jamo
        ("\uac01", True),  # precomposed Hangul syllable
    ],
)
def test_text_is_never_normalized(text: str, nfc_stable: bool) -> None:
    c = canon(text.encode())
    assert c.text == text
    assert c.text.encode() == text.encode()
    assert c.nfc_stable is nfc_stable


def test_nfd_document_stays_nfd() -> None:
    nfd = unicodedata.normalize("NFD", "Participaci\u00f3n ciudadana en la regi\u00f3n, a\u00f1o 2026.\n")
    c = canon(nfd.encode())
    assert c.text == nfd
    assert c.text != unicodedata.normalize("NFC", nfd)
    assert not c.nfc_stable


@pytest.mark.parametrize(
    "text",
    [
        "\U0001f6b2",  # bicycle (astral)
        "\U0001f468\u200d\U0001f469\u200d\U0001f467\u200d\U0001f466",  # ZWJ family
        "\U0001f1e8\U0001f1f7\U0001f1ea\U0001f1f8",  # two flags
        "\U0001f44d\U0001f3fd",  # skin tone modifier
        "\U0001d400\U0001d401",  # mathematical letters
        "\u6211\u6bcf\u5929",  # CJK
        "\u0915\u094d\u0937",  # Devanagari conjunct
    ],
)
def test_emoji_and_other_scripts_are_kept_exactly(text: str) -> None:
    c = canon(text.encode())
    assert c.text == text
    assert c.cp_length == len(text)


# --- rejection -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "offset"),
    [
        (b"\x80", 0),  # lone continuation byte
        (b"ab\xff", 2),  # byte never valid in UTF-8
        (b"ab\xc3", 2),  # truncated 2-byte sequence at end
        (b"ab\xe2\x82", 2),  # truncated 3-byte sequence at end
        (b"ab\xf0\x9f\x9a", 2),  # truncated 4-byte sequence at end
        (b"a\xc3(b", 1),  # invalid continuation byte
        (b"\xc0\xaf", 0),  # overlong encoding of '/'
        (b"\xe0\x80\xaf", 0),  # overlong 3-byte encoding
        (b"x\xed\xa0\x80y", 1),  # encoded surrogate U+D800 (CESU-8 style)
        (b"\xf4\x90\x80\x80", 0),  # above U+10FFFF
        (b"\xf8\x88\x80\x80\x80", 0),  # 5-byte form
        (b"ok\nok\n\xe9t\xe9", 6),  # Latin-1, not UTF-8: first error reported
        (BOM_BYTES + b"\x80", 3),  # offsets count the BOM bytes
    ],
)
def test_invalid_utf8_is_rejected_with_first_byte_offset(raw: bytes, offset: int) -> None:
    with pytest.raises(InvalidUtf8Error) as info:
        canon(raw)
    assert info.value.byte_offset == offset
    assert info.value.code == "TEXT_INVALID_UTF8"


@pytest.mark.parametrize(("raw", "offset"), [(b"\x00", 0), (b"ab\x00cd", 2), (BOM_BYTES + b"a\x00", 4)])
def test_nul_is_rejected_with_byte_offset(raw: bytes, offset: int) -> None:
    with pytest.raises(NulCharacterError) as info:
        canon(raw)
    assert info.value.byte_offset == offset


def test_errors_do_not_contain_document_content() -> None:
    secret = "PARTICIPANTE_CONFIDENCIAL"
    for raw in (f"{secret}\xff".encode("latin-1"), f"{secret}\x00".encode()):
        with pytest.raises(UnsupportedTextError) as info:
            canon(raw)
        assert secret not in str(info.value)
        assert secret not in repr(info.value.args)


# --- limits --------------------------------------------------------------------------------------------------------


def test_byte_limit_is_inclusive_and_checked_before_decoding() -> None:
    limits = TextLimits(max_input_bytes=4, max_code_points=100)
    assert canonicalize(b"abcd", limits).text == "abcd"
    with pytest.raises(InputTooLargeError) as info:
        canonicalize(b"\xff\xff\xff\xff\xff", limits)  # invalid too, but size wins
    assert (info.value.size, info.value.limit, info.value.unit) == (5, 4, "bytes")


def test_code_point_limit_applies_to_canonical_text() -> None:
    limits = TextLimits(max_input_bytes=100, max_code_points=3)
    assert canonicalize(BOM_BYTES + b"a\r\nb", limits).text == "a\nb"  # BOM and CR not counted
    assert canonicalize("\U0001f6b2\U0001f6b2\U0001f6b2".encode(), limits).cp_length == 3  # 12 bytes, 3 code points
    with pytest.raises(InputTooLargeError) as info:
        canonicalize(b"abcd", limits)
    assert (info.value.size, info.value.limit, info.value.unit) == (4, 3, "code points")


@pytest.mark.parametrize(("max_bytes", "max_cps"), [(0, 1), (1, 0), (-1, 1), (True, 1), (1, 2.0)])
def test_limits_must_be_positive_ints(max_bytes: object, max_cps: object) -> None:
    with pytest.raises(ValueError):
        TextLimits(max_input_bytes=max_bytes, max_code_points=max_cps)  # type: ignore[arg-type]


# --- hashes --------------------------------------------------------------------------------------------------------


def test_hashes_cover_original_bytes_and_canonical_text() -> None:
    raw = BOM_BYTES + "Caf\u00e9\r\n".encode()
    c = canon(raw)
    assert c.original_sha256 == hashlib.sha256(raw).hexdigest()
    assert c.text_sha256 == hashlib.sha256("Caf\u00e9\n".encode()).hexdigest()
    assert c.original_sha256 != c.text_sha256


# --- properties ----------------------------------------------------------------------------------------------------

SPECIAL = ["\r", "\n", "\r\n", "\ufeff", "\u2028", "\u2029", "\u0301", "\u200d", "\U0001f468", "\U0001f1e8", "e\u0301"]
TEXT = st.lists(
    st.one_of(st.characters(codec="utf-8", exclude_characters="\x00"), st.sampled_from(SPECIAL)), max_size=60
).map("".join)


@given(TEXT)
def test_canonical_text_equals_input_with_line_breaks_unified(text: str) -> None:
    c = canon(text.encode())
    body = text[1:] if text.startswith("\ufeff") else text
    assert c.text == body.replace("\r\n", "\n").replace("\r", "\n")
    assert c.had_bom is text.startswith("\ufeff")
    assert "\r" not in c.text
    assert c.cp_length == len(c.text)
    assert c.nfc_stable is unicodedata.is_normalized("NFC", c.text)


@given(TEXT)
def test_canonicalization_is_idempotent_on_its_output(text: str) -> None:
    once = canon(text.encode())
    twice = canon(once.text.encode())
    if once.text.startswith("\ufeff"):
        # Known limit, not a defect of this code: written out as UTF-8, a canonical text that begins with U+FEFF is
        # indistinguishable from a BOM, so re-importing it drops that character (see the open question in the report).
        assert twice.text == once.text[1:]
    else:
        assert twice.text == once.text
    assert twice.eol_style in ("LF", "none")


@given(TEXT)
def test_a_leading_bom_changes_only_had_bom_and_original_bytes(text: str) -> None:
    plain, with_bom = canon(text.encode()), canon(BOM_BYTES + text.encode())
    if not text.startswith("\ufeff"):
        assert (with_bom.text, with_bom.had_bom, plain.had_bom) == (plain.text, True, False)
        assert with_bom.text_sha256 == plain.text_sha256


@given(st.binary(max_size=64))
def test_arbitrary_bytes_either_canonicalize_or_raise_a_reported_error(data: bytes) -> None:
    try:
        c = canon(data)
    except UnsupportedTextError:
        return
    assert "\r" not in c.text and "\x00" not in c.text
    assert c.original_sha256 == hashlib.sha256(data).hexdigest()


def test_eol_style_helper_matches_canonicalize() -> None:
    assert eol_style("a\r\nb\rc") == "mixed"
    assert eol_style("") == "none"


#: UNICODE_CONTRACT 2a example: U+1ACF is new in Unicode 17 (combining class 230) and precedes U+0323 (class 220).
#: Measured in Stage 4.3e: CPython 3.14.7 (Unicode 16.0.0) reports the text NFC-stable (U+1ACF unassigned, class 0);
#: CPython 3.15 (Unicode 17.0.0) does not (canonical reordering, then a + U+0323 composes to U+1EA1).
UNICODE_17_SENSITIVE = "a\u1acf\u0323"


def test_new_imports_use_unicode_17_for_the_informational_flag_only() -> None:
    raw = UNICODE_17_SENSITIVE.encode("utf-8")
    c = canonicalize(raw, TextLimits(max_input_bytes=64, max_code_points=64))
    assert unicodedata.unidata_version == "17.0.0"
    assert c.nfc_stable is False  # Unicode 17: not NFC-stable (Unicode 16 said True)
    assert c.text == UNICODE_17_SENSITIVE  # never normalized: same code points, same order
    assert c.cp_length == 3 and c.text.encode("utf-8") == raw
    assert hashlib.sha256(c.text.encode("utf-8")).hexdigest() == hashlib.sha256(raw).hexdigest()
