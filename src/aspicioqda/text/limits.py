"""Input limits for text import.

``PRODUCT_TEXT_LIMITS`` are the **provisional MVP defaults** set by the user for Stage 5.2 (decision C10 had no
accepted numbers; the earlier 64 MiB figure was only a proposal): at most 8 MiB of raw input bytes and at most
4,000,000 code points of canonical text per document. They are conservative product limits, **not measured
performance limits**. Input over a limit is refused, never truncated. Callers may pass stricter ``TextLimits``
(tests, special imports), never looser ones (``within_product_limits``).
"""

from dataclasses import dataclass
from typing import Final


@dataclass(frozen=True, slots=True)
class TextLimits:
    """Upper bounds checked before (bytes) and after (code points) decoding. Both are inclusive."""

    max_input_bytes: int
    max_code_points: int

    def __post_init__(self) -> None:
        for name in ("max_input_bytes", "max_code_points"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive int")


#: Provisional MVP defaults (Stage 5.2; see the module docstring). Not proven performance limits.
PRODUCT_TEXT_LIMITS: Final = TextLimits(max_input_bytes=8 * 1024 * 1024, max_code_points=4_000_000)


def within_product_limits(limits: TextLimits) -> bool:
    """Whether ``limits`` is at least as strict as ``PRODUCT_TEXT_LIMITS`` in both bounds."""
    return (
        limits.max_input_bytes <= PRODUCT_TEXT_LIMITS.max_input_bytes
        and limits.max_code_points <= PRODUCT_TEXT_LIMITS.max_code_points
    )
