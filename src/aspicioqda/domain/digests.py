"""SHA-256 digests as lowercase hexadecimal text (ADR-002, ADR-007, DATA_MODEL §2).

The single implementation shared by the text layer (canonicalization) and the storage layer (repository checks).
``aspicioqda.text.hashing`` re-exports these functions unchanged (decision D6).
"""

import hashlib


def sha256_bytes(data: bytes) -> str:
    """Digest of the exact bytes, e.g. a source file's original bytes."""
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    """Digest of the text's strict UTF-8 encoding. Text containing lone surrogates is rejected (UnicodeEncodeError)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
