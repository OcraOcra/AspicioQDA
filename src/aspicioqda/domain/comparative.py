"""Pure domain comparative retrieval model and canonical value validation (Stage A11.1).

Defines the immutable query specification for Milestone A11 (Basic comparative retrieval: the same code retrieval
compared across ordered slices along one axis, either document groups or canonical values of one typed document
attribute):

- ``ComparisonAxis``: ``GROUPS`` (``"groups"``) or ``ATTRIBUTE`` (``"attribute"``);
- ``MIN_COMPARISON_SLICES`` (2) and ``MAX_COMPARISON_SLICES`` (20);
- ``AttributeSliceSpec``: one canonical value (stored verbatim without trimming or Unicode normalization) or ``None``
  for explicit "Sin valor" (absence of a stored row);
- ``GroupComparison``: ordered tuple of distinct canonical ``DocumentGroupId``s (no synthetic "Sin grupo" slice),
  with explicit ``restricted_to`` pruning;
- ``AttributeComparison``: one canonical ``AttributeId`` plus an ordered tuple of distinct ``AttributeSliceSpec``s;
- ``ComparativeQuery``: one canonical ``CodeId``, exact ``bool`` ``include_subcodes``, and one comparison axis
  (pure slice comparison, no nested base filter);
- ``check_comparative_values``: validates an attribute comparison against known ``AttributeType`` definitions in
  deterministic sorted value order via ``domain.attribute_values.check_canonical``.

Errors carry field/entity/reason tokens and canonical UUIDs only, never user text, canonical values or entity names
(PRIVACY_SECURITY P3). No I/O, no SQLite, no Qt, no regex.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from aspicioqda.domain.attribute_values import AttributeType, check_canonical
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import AttributeId, CodeId, DocumentGroupId, InvalidIdError, parse_id

MIN_COMPARISON_SLICES: Final = 2
MAX_COMPARISON_SLICES: Final = 20

_QUERY_FIELD: Final = "comparative_query"
_VALUE_FIELD: Final = "comparison_value"


class ComparisonAxis(StrEnum):
    """The axis along which a comparative retrieval partitions documents."""

    GROUPS = "groups"
    ATTRIBUTE = "attribute"


def _invalid_query(reason: str, *entity_ids: str, code: ErrorCode = ErrorCode.CONSTRAINT_VIOLATION) -> ValidationError:
    return ValidationError(code, entity_ids=entity_ids, detail={"field": _QUERY_FIELD, "reason": reason})


def _invalid_value(reason: str, code: ErrorCode = ErrorCode.INVALID_TEXT_VALUE) -> ValidationError:
    return ValidationError(code, detail={"field": _VALUE_FIELD, "reason": reason})


def _check_id(value: object, reason: str) -> None:
    """Require an exact canonical lowercase UUID string; anything else is refused, never repaired."""
    if type(value) is not str:
        raise _invalid_query(reason)
    try:
        canonical = parse_id(value)
    except InvalidIdError:
        raise _invalid_query(reason) from None
    if canonical != value:
        raise _invalid_query(reason)


@dataclass(frozen=True, slots=True)
class AttributeSliceSpec:
    """One slice of an attribute comparison: an exact canonical value or ``None`` for explicit "Sin valor".

    Non-``None`` values are kept verbatim (no trimming, no case change, no Unicode normalization) and must be non-empty
    strings free of U+0000 and lone surrogates. Type-specific canonical validation runs in ``check_comparative_values``.
    """

    value: str | None

    def __post_init__(self) -> None:
        if self.value is None:
            return
        if type(self.value) is not str:
            raise _invalid_value("value_type", code=ErrorCode.CONSTRAINT_VIOLATION)
        if self.value == "":
            raise _invalid_value("empty", code=ErrorCode.INVALID_TEXT_VALUE)
        if "\x00" in self.value:
            raise _invalid_value("nul_character", code=ErrorCode.INVALID_TEXT_VALUE)
        if any(0xD800 <= ord(char) <= 0xDFFF for char in self.value):
            raise _invalid_value("lone_surrogate", code=ErrorCode.INVALID_TEXT_VALUE)

    @property
    def is_missing(self) -> bool:
        """Whether this slice selects documents with no stored row ("Sin valor")."""
        return self.value is None


@dataclass(frozen=True, slots=True)
class GroupComparison:
    """Ordered comparison across distinct document groups (excludes any synthetic "Sin grupo" slice)."""

    group_ids: tuple[DocumentGroupId, ...]

    def __post_init__(self) -> None:
        if type(self.group_ids) is not tuple:
            raise _invalid_query("group_ids_not_a_tuple")
        if len(self.group_ids) < MIN_COMPARISON_SLICES:
            raise _invalid_query("too_few_slices")
        if len(self.group_ids) > MAX_COMPARISON_SLICES:
            raise _invalid_query("too_many_slices", code=ErrorCode.VALUE_TOO_LARGE)
        seen: set[DocumentGroupId] = set()
        for group_id in self.group_ids:
            _check_id(group_id, "group_id_format")
            if group_id in seen:
                raise _invalid_query("duplicate_slice", group_id)
            seen.add(group_id)

    @property
    def axis(self) -> ComparisonAxis:
        return ComparisonAxis.GROUPS

    def restricted_to(self, known_groups: Collection[DocumentGroupId]) -> GroupComparison | None:
        """Keep ids present in ``known_groups`` in their original order, returning ``None`` when fewer than
        ``MIN_COMPARISON_SLICES`` remain (never returns a degenerate 1-slice comparison)."""
        kept = tuple(group_id for group_id in self.group_ids if group_id in known_groups)
        if len(kept) < MIN_COMPARISON_SLICES:
            return None
        return GroupComparison(kept)


@dataclass(frozen=True, slots=True)
class AttributeComparison:
    """Ordered comparison across distinct values (and optionally explicit "Sin valor") of one typed attribute."""

    attribute_id: AttributeId
    slices: tuple[AttributeSliceSpec, ...]

    def __post_init__(self) -> None:
        _check_id(self.attribute_id, "attribute_id_format")
        if type(self.slices) is not tuple:
            raise _invalid_query("slices_not_a_tuple", self.attribute_id)
        if len(self.slices) < MIN_COMPARISON_SLICES:
            raise _invalid_query("too_few_slices", self.attribute_id)
        if len(self.slices) > MAX_COMPARISON_SLICES:
            raise _invalid_query("too_many_slices", self.attribute_id, code=ErrorCode.VALUE_TOO_LARGE)
        seen: set[str | None] = set()
        for spec in self.slices:
            if type(spec) is not AttributeSliceSpec:
                raise _invalid_query("slice_type", self.attribute_id)
            if spec.value in seen:
                raise _invalid_query("duplicate_slice", self.attribute_id)
            seen.add(spec.value)

    @property
    def axis(self) -> ComparisonAxis:
        return ComparisonAxis.ATTRIBUTE


@dataclass(frozen=True, slots=True)
class ComparativeQuery:
    """Pure slice comparison specification: one code (optionally with subcodes) across ordered slices on one axis."""

    code_id: CodeId
    include_subcodes: bool
    axis: GroupComparison | AttributeComparison

    def __post_init__(self) -> None:
        _check_id(self.code_id, "code_id_format")
        if type(self.include_subcodes) is not bool:
            raise _invalid_query("include_subcodes_not_bool", self.code_id)
        if type(self.axis) not in (GroupComparison, AttributeComparison):
            raise _invalid_query("axis_type", self.code_id)

    @property
    def comparison_axis(self) -> ComparisonAxis:
        return self.axis.axis

    @property
    def slice_count(self) -> int:
        if isinstance(self.axis, GroupComparison):
            return len(self.axis.group_ids)
        return len(self.axis.slices)

    def restricted_to_groups(self, known_groups: Collection[DocumentGroupId]) -> ComparativeQuery | None:
        """Narrow a group comparison to ``known_groups`` (returning ``None`` when fewer than ``MIN_COMPARISON_SLICES``
        remain). Attribute comparisons are returned unchanged."""
        if isinstance(self.axis, GroupComparison):
            narrowed = self.axis.restricted_to(known_groups)
            if narrowed is None:
                return None
            return ComparativeQuery(self.code_id, self.include_subcodes, narrowed)
        return self

    def references_attribute(self, attribute_id: AttributeId) -> bool:
        """Whether this query compares slices of ``attribute_id``."""
        return isinstance(self.axis, AttributeComparison) and self.axis.attribute_id == attribute_id


def check_comparative_values(query: ComparativeQuery, types: Mapping[AttributeId, AttributeType]) -> None:
    """Refuse ``query`` unless, for an attribute comparison, its attribute exists in ``types`` and every non-missing
    slice value is the canonical text of that attribute's type (``domain.attribute_values``: no rounding, trimming or
    normalization).

    A group comparison needs no attribute-type check and returns ``None``. Non-missing slice values are validated in
    sorted canonical string order so the first error raised is deterministic and independent of caller slice order.
    Every raised ``ValidationError`` carries ``entity_ids=(attribute_id,)`` and never repeats user text.
    """
    if type(query) is not ComparativeQuery:
        raise _invalid_query("query_type")
    if isinstance(query.axis, GroupComparison):
        return
    attribute_id = query.axis.attribute_id
    if attribute_id not in types:
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND,
            entity_ids=(attribute_id,),
            detail={"entity": "attribute", "reason": "unknown"},
        )
    attr_type = types[attribute_id]
    for value in sorted(spec.value for spec in query.axis.slices if spec.value is not None):
        try:
            check_canonical(attr_type, value, field=_VALUE_FIELD)
        except ValidationError as exc:
            raise ValidationError(exc.code, entity_ids=(attribute_id,), detail=dict(exc.detail)) from None
