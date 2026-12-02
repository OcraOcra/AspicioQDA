"""Entity identifiers (ADR-006).

Every entity id is a UUID stored as lowercase canonical text (8-4-4-4-12 hex digits). New ids are random
UUIDv4. Imported GUIDs keep their value, whatever their version, and are parsed into the same canonical form.
Each entity kind has its own static type so that, for example, a document id cannot be passed where a
revision id is expected.
"""

import re
import uuid
from typing import NewType

ProjectId = NewType("ProjectId", str)
AuthorId = NewType("AuthorId", str)
DocumentId = NewType("DocumentId", str)
RevisionId = NewType("RevisionId", str)
QuotationId = NewType("QuotationId", str)
CodeId = NewType("CodeId", str)
CodingId = NewType("CodingId", str)
DocumentGroupId = NewType("DocumentGroupId", str)
AttributeId = NewType("AttributeId", str)
MemoId = NewType("MemoId", str)

_CANONICAL = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


class InvalidIdError(ValueError):
    """Text that is not a UUID in canonical hyphenated form."""


def new_id() -> str:
    """Return a new random UUIDv4 in lowercase canonical form."""
    return str(uuid.uuid4())


def parse_id(text: str) -> str:
    """Return the lowercase canonical form of a hyphenated UUID.

    Upper- and mixed-case input is accepted (REFI-QDA writes uppercase GUIDs). Braces, URN prefixes,
    missing hyphens and surrounding whitespace are rejected rather than repaired.
    """
    if _CANONICAL.fullmatch(text) is None:
        raise InvalidIdError("not a canonical hyphenated UUID")
    return text.lower()
