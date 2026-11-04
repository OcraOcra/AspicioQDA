"""D6: one SHA-256 implementation in the domain layer, re-exported unchanged by the text layer."""

import re
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from aspicioqda.domain import digests
from aspicioqda.text import hashing

SRC = Path(__file__).resolve().parents[2] / "src" / "aspicioqda"


def test_text_hashing_reexports_the_domain_functions() -> None:
    assert hashing.sha256_bytes is digests.sha256_bytes
    assert hashing.sha256_text is digests.sha256_text
    assert hashing.__all__ == ["sha256_bytes", "sha256_text"]


def test_hashlib_is_used_in_one_place_only() -> None:
    users = sorted(
        path.relative_to(SRC).as_posix()
        for path in SRC.rglob("*.py")
        if re.search(r"^\s*(import hashlib|from hashlib\b)", path.read_text(encoding="utf-8"), re.M)
    )
    assert users == ["domain/digests.py"]


@given(st.binary(max_size=256), st.text(alphabet=st.characters(codec="utf-8"), max_size=64))
def test_results_are_unchanged(data: bytes, text: str) -> None:
    import hashlib

    assert digests.sha256_bytes(data) == hashlib.sha256(data).hexdigest()
    assert digests.sha256_text(text) == hashlib.sha256(text.encode("utf-8")).hexdigest()
