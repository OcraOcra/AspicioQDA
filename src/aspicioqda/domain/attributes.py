"""Attribute-name policy (Stage A7.4): the policy of document groups, applied to attribute definitions.

An attribute name is an application-command rule, **not** a database constraint (the v2 schema only requires a
non-empty name without U+0000, unique by exact stored text). It is exactly the rule approved for group names
(``domain.groups``): 1 to 128 Unicode code points, not empty, not whitespace-only, no U+0000, no lone surrogate; an
accepted name is stored exactly as given (no trimming, no normalization: NFC and NFD spellings are different names)
and is unique by exact comparison. Errors carry a field name and a reason token, never the name.

No I/O, no SQLite, no Qt.
"""

from typing import Final

from aspicioqda.domain.groups import MAX_GROUP_NAME_CODE_POINTS, check_group_name

MAX_ATTRIBUTE_NAME_CODE_POINTS: Final = MAX_GROUP_NAME_CODE_POINTS


def check_attribute_name(name: str) -> None:
    """Refuse a name that breaks the policy above (``ValidationError``); nothing is repaired or normalized."""
    check_group_name(name)
