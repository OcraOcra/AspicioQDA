"""SHA-256 digests as lowercase hexadecimal text (ADR-002, ADR-007, DATA_MODEL §2).

The implementation lives in ``aspicioqda.domain.digests`` so the storage layer can use the same functions without
depending on the text layer (decision D6). This module keeps the Stage 2 import path working unchanged.
"""

from aspicioqda.domain.digests import sha256_bytes as sha256_bytes
from aspicioqda.domain.digests import sha256_text as sha256_text

__all__ = ["sha256_bytes", "sha256_text"]
