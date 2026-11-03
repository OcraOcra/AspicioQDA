"""Configurable input limits for text import.

There is deliberately **no product default** here: the limit values are an open decision (M1 plan, decision C10;
the 64 MiB figure is only a proposal). Every caller passes an explicit ``TextLimits``.
"""

from dataclasses import dataclass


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
