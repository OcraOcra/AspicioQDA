"""Retrieval filter criteria (Stage A9.1b): a pure value model that narrows the documents of a code retrieval.

A retrieval filter has two independent dimensions, combined with AND:

- **documents**: zero or more individually selected document ids. A document passes if it is **one of** them (OR).
  An empty selection imposes no document restriction.
- **group and attribute conditions**: an ordinary ``DocumentFilter`` (Stage A7.6), reused as it is. Groups combine
  with OR; each attribute with something selected is one condition, different attributes combine with AND, the values
  of one attribute combine with OR, and "Sin valor" (``include_missing``) means *no stored row*, never ``false`` or an
  empty text. The group part and the attribute part combine with AND.

So a document passes when it is among the selected documents (if any) AND the ``DocumentFilter`` accepts its group
memberships and attribute values. Every dimension only narrows: adding a selection to the group or attribute part, or
removing one from the document part, can never add a document. An empty dimension imposes no restriction, and the empty
retrieval filter restricts nothing.

Comparison is **exact equality of the stored canonical text** and nothing else (ADR-003, ``attribute_values``): case-,
accent-, whitespace- and normalization-sensitive (NFC and NFD are different), numbers and dates compared as canonical
text, never as floats or ranges, no negation and no approximate match. The matching of groups and attributes is *not*
implemented here: ``passes`` delegates to ``domain.document_filter.matches``, so there is one implementation of those
rules.

References are stable ids. This module checks that document ids are well-formed (exactly a canonical lowercase UUID,
never repaired) and that the value has one canonical shape; whether a document, group or attribute **exists** is the
application's check inside its read transaction (``REFERENCE_NOT_FOUND``, a later stage). Nothing is pruned silently:
``restricted_to`` is the explicit, caller-requested way to drop references that are no longer known, and neither
validation nor matching ever does it. Errors name fields and reason tokens, never a value or a name (PRIVACY_SECURITY
P3). No I/O, no SQLite, no Qt.
"""

from collections.abc import Collection, Iterable, Mapping, Set
from dataclasses import dataclass
from typing import Final

from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.document_filter import EMPTY_FILTER, DocumentFilter, check_condition_values, matches
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import AttributeId, DocumentId, InvalidIdError, parse_id

_FIELD: Final = "retrieval_filter"


def _invalid(reason: str) -> ValidationError:
    return ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": _FIELD, "reason": reason})


def _check_id(value: object, reason: str) -> None:
    """Exactly a canonical lowercase id (the rule ``DocumentFilter`` applies to its group and attribute ids):
    anything else is refused, never repaired."""
    if type(value) is not str:
        raise _invalid(reason)
    try:
        canonical = parse_id(value)
    except InvalidIdError:
        raise _invalid(reason) from None
    if canonical != value:
        raise _invalid(reason)


@dataclass(frozen=True, slots=True)
class RetrievalFilter:
    """The whole retrieval filter: selected document ids (OR) AND a ``DocumentFilter`` (groups and attributes).

    ``documents`` is the A7.6 filter, unchanged: the name says which part of the retrieval it narrows, not that it
    holds documents.
    """

    document_ids: frozenset[DocumentId] = frozenset()
    documents: DocumentFilter = EMPTY_FILTER

    def __post_init__(self) -> None:
        if type(self.document_ids) is not frozenset:
            raise _invalid("document_ids_not_a_frozenset")
        for document_id in self.document_ids:
            _check_id(document_id, "document_id_format")
        if type(self.documents) is not DocumentFilter:
            raise _invalid("documents_not_a_document_filter")

    @staticmethod
    def of(document_ids: Iterable[DocumentId] = (), documents: DocumentFilter = EMPTY_FILTER) -> RetrievalFilter:
        """The filter for these parts (repeated document ids count once)."""
        return RetrievalFilter(frozenset(document_ids), documents)

    @property
    def is_empty(self) -> bool:
        """No document, no group and no attribute condition: the filter restricts nothing."""
        return not self.document_ids and self.documents.is_empty

    def restricted_to(
        self,
        known_documents: Collection[str],
        known_groups: Collection[str],
        known_attributes: Collection[str],
    ) -> RetrievalFilter:
        """A new filter without the documents, groups and attribute conditions whose ids are not in the given
        collections (used when the caller learns that a document, group or attribute is gone). This filter is not
        changed. Selected values of a kept attribute condition are never dropped (``DocumentFilter.restricted_to``)."""
        return RetrievalFilter(
            frozenset(d for d in self.document_ids if d in known_documents),
            self.documents.restricted_to(known_groups, known_attributes),
        )


#: The filter that restricts nothing.
EMPTY_RETRIEVAL_FILTER: Final = RetrievalFilter()


def check_retrieval_values(criteria: RetrievalFilter, types: Mapping[AttributeId, AttributeType]) -> None:
    """Refuse the filter unless every attribute exists in ``types`` and every selected value is the canonical text of
    its attribute's type: ``DocumentFilter``'s own check (``check_condition_values``), applied to the nested filter.
    An unknown attribute is ``REFERENCE_NOT_FOUND``; a non-canonical value carries the attribute's id. The document
    ids are not looked up here (the domain has no document list)."""
    check_condition_values(criteria.documents, types)


def passes(
    criteria: RetrievalFilter, document_id: DocumentId, memberships: Set[str], values: Mapping[AttributeId, str]
) -> bool:
    """Whether one document passes ``criteria`` (pure; no I/O): it is among the selected documents, if any, AND the
    A7.6 predicate accepts its group ``memberships`` and attribute ``values`` (a missing value is simply absent
    from ``values``). The group and attribute rules are those of ``domain.document_filter.matches``, not a copy."""
    if criteria.document_ids and document_id not in criteria.document_ids:
        return False
    return matches(criteria.documents, memberships, values)
