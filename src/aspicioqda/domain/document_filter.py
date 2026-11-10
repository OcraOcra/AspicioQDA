"""Document-navigator filter criteria (Stage A7.6): a pure value model and its matching predicate.

A filter narrows the **Documentos** list. It has two independent parts, combined with AND:

- **groups**: zero or more document-group ids. A document passes if it belongs to **at least one** selected group
  (OR). An empty selection imposes no group restriction. A document in several selected groups passes once.
- **attribute conditions**: zero or more, **at most one per attribute**. Different attributes combine with AND. Inside
  one condition the selected canonical values combine with OR, and ``include_missing`` ("Sin valor") adds the
  documents that have **no stored value row** for that attribute (a missing value is the absence of a row, never an
  empty text or ``false``: for a boolean attribute ``true``, ``false`` and missing are three different states). A
  condition holding only ``include_missing`` is valid.

Comparison is **exact equality of the stored canonical text** and nothing else (ADR-003, ``attribute_values``): text
is case-, accent-, whitespace- and normalization-sensitive (NFC and NFD are different values), numbers and dates are
compared as their canonical strings, never as floats, ranges or dates. There is no negation and no approximate match.

References are stable ids. This module checks that ids and values are well-formed and that the criteria have one
canonical shape (conditions ordered by attribute id, no duplicates, none empty); whether an id exists is the
application's check (``REFERENCE_NOT_FOUND``) and whether a value is canonical **for its attribute's type** is
``check_condition_values``. Nothing is repaired, trimmed or normalized, and errors name fields and reason tokens, never
a value (PRIVACY_SECURITY P3). No I/O, no SQLite, no Qt.
"""

from collections.abc import Collection, Iterable, Mapping, Set
from dataclasses import dataclass
from typing import Final

from aspicioqda.domain.attribute_values import AttributeType, check_canonical
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import AttributeId, DocumentGroupId, InvalidIdError, parse_id

_FIELD: Final = "document_filter"


def _invalid(reason: str, *entity_ids: str) -> ValidationError:
    return ValidationError(
        ErrorCode.CONSTRAINT_VIOLATION, entity_ids=entity_ids, detail={"field": _FIELD, "reason": reason}
    )


def _check_id(value: object, reason: str) -> None:
    """Exactly a canonical lowercase id: anything else is refused, never repaired."""
    if type(value) is not str:
        raise _invalid(reason)
    try:
        canonical = parse_id(value)
    except InvalidIdError:
        raise _invalid(reason) from None
    if canonical != value:
        raise _invalid(reason)


@dataclass(frozen=True, slots=True)
class AttributeCondition:
    """One attribute's condition: the exact canonical values accepted (OR) and whether "no value" is accepted too."""

    attribute_id: AttributeId
    values: frozenset[str]
    include_missing: bool = False

    def __post_init__(self) -> None:
        _check_id(self.attribute_id, "attribute_id_format")
        if type(self.values) is not frozenset:
            raise _invalid("values_not_a_frozenset")
        if any(type(value) is not str for value in self.values):
            raise _invalid("value_not_text")
        if type(self.include_missing) is not bool:
            raise _invalid("include_missing_not_bool")
        if not self.values and not self.include_missing:
            raise _invalid("empty_condition", self.attribute_id)

    def accepts(self, stored: str | None) -> bool:
        """Whether a document whose stored value is ``stored`` (``None``: no row) passes this condition."""
        if stored is None:
            return self.include_missing
        return stored in self.values


@dataclass(frozen=True, slots=True)
class DocumentFilter:
    """The whole filter: group ids (OR) AND attribute conditions (one per attribute, in attribute-id order)."""

    group_ids: frozenset[DocumentGroupId] = frozenset()
    conditions: tuple[AttributeCondition, ...] = ()

    def __post_init__(self) -> None:
        if type(self.group_ids) is not frozenset:
            raise _invalid("group_ids_not_a_frozenset")
        for group_id in self.group_ids:
            _check_id(group_id, "group_id_format")
        if type(self.conditions) is not tuple:
            raise _invalid("conditions_not_a_tuple")
        previous: str | None = None
        for condition in self.conditions:
            if type(condition) is not AttributeCondition:
                raise _invalid("condition_type")
            if previous is not None and condition.attribute_id == previous:
                raise _invalid("duplicate_condition", condition.attribute_id)
            if previous is not None and condition.attribute_id < previous:
                raise _invalid("conditions_not_ordered", condition.attribute_id)
            previous = condition.attribute_id

    @staticmethod
    def of(group_ids: Iterable[DocumentGroupId], conditions: Iterable[AttributeCondition]) -> DocumentFilter:
        """The canonical filter for these parts: conditions ordered by attribute id. A repeated attribute is refused
        (``duplicate_condition``), never merged."""
        return DocumentFilter(
            frozenset(group_ids),
            tuple(sorted(conditions, key=lambda c: c.attribute_id if type(c) is AttributeCondition else "")),
        )

    @property
    def is_empty(self) -> bool:
        """No group and no condition: the filter restricts nothing."""
        return not self.group_ids and not self.conditions

    @property
    def attribute_ids(self) -> tuple[AttributeId, ...]:
        return tuple(condition.attribute_id for condition in self.conditions)

    def condition_for(self, attribute_id: str) -> AttributeCondition | None:
        return next((c for c in self.conditions if c.attribute_id == attribute_id), None)

    def restricted_to(self, known_groups: Collection[str], known_attributes: Collection[str]) -> DocumentFilter:
        """The same filter without the groups and attribute conditions whose ids are not in the given collections
        (used when a group or an attribute was deleted). Selected values of a kept condition are never dropped."""
        return DocumentFilter(
            frozenset(g for g in self.group_ids if g in known_groups),
            tuple(c for c in self.conditions if c.attribute_id in known_attributes),
        )


#: The filter that restricts nothing.
EMPTY_FILTER: Final = DocumentFilter()


def check_condition_values(criteria: DocumentFilter, types: Mapping[AttributeId, AttributeType]) -> None:
    """Refuse the criteria unless every attribute exists in ``types`` and every selected value is the canonical text
    of its attribute's type (``domain.attribute_values``: no rounding, no trimming, no normalization).

    An unknown attribute is ``REFERENCE_NOT_FOUND`` (never ignored); a non-canonical value is the canonical-value
    error of ``attribute_values`` carrying the attribute's id. Iteration order is the criteria's own canonical order,
    so the first problem found is deterministic.
    """
    for condition in criteria.conditions:
        kind = types.get(condition.attribute_id)
        if kind is None:
            raise ValidationError(
                ErrorCode.REFERENCE_NOT_FOUND,
                entity_ids=(condition.attribute_id,),
                detail={"entity": "attribute", "reason": "unknown"},
            )
        for value in sorted(condition.values):
            try:
                check_canonical(kind, value, field="filter_value")
            except ValidationError as exc:
                raise ValidationError(exc.code, entity_ids=(condition.attribute_id,), detail=dict(exc.detail)) from None


def matches(criteria: DocumentFilter, memberships: Set[str], values: Mapping[AttributeId, str]) -> bool:
    """Whether one document passes ``criteria`` (pure; no I/O).

    ``memberships`` are the ids of the groups the document belongs to and ``values`` maps attribute id to its stored
    canonical value (attributes without a value are absent from the mapping, which is what "missing" means).
    """
    if criteria.group_ids and criteria.group_ids.isdisjoint(memberships):
        return False
    return all(condition.accepts(values.get(condition.attribute_id)) for condition in criteria.conditions)
