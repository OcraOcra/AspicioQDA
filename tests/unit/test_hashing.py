"""SHA-256 helpers against published test vectors (FIPS 180-4 examples) and the UTF-8 encoding rule."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from aspicioqda.text.hashing import sha256_bytes, sha256_text

EMPTY = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
ABC = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
ABC_448 = "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"


def test_known_vectors() -> None:
    assert sha256_bytes(b"") == EMPTY
    assert sha256_bytes(b"abc") == ABC
    assert sha256_bytes(b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq") == ABC_448
    assert sha256_text("") == EMPTY
    assert sha256_text("abc") == ABC


def test_text_digest_is_over_utf8_bytes() -> None:
    assert sha256_text("\u00e9") == sha256_bytes(b"\xc3\xa9")
    assert sha256_text("e\u0301") == sha256_bytes(b"e\xcc\x81")
    assert sha256_text("\u00e9") != sha256_text("e\u0301")  # no normalization before hashing
    assert sha256_text("\U0001f6b2") == sha256_bytes(b"\xf0\x9f\x9a\xb2")


def test_lone_surrogate_text_is_rejected() -> None:
    with pytest.raises(UnicodeEncodeError):
        sha256_text("a\ud800b")


@given(st.text(alphabet=st.characters(codec="utf-8")))
def test_digest_is_lowercase_hex_and_consistent(text: str) -> None:
    digest = sha256_text(text)
    assert len(digest) == 64 and digest == digest.lower()
    assert digest == sha256_bytes(text.encode("utf-8"))
