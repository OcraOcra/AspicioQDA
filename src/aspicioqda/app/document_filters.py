"""Document-navigator filtering: read-only application queries (Stage A7.6).

Two queries, each in **one** read transaction of the session's store (SQLite enforces read-only, nothing is written,
migrated or backed up) with deterministic order and immutable results:

- ``document_filter_options``: what the filter dialog can offer, from what is stored now: every group with its member
  count and every attribute with its **distinct stored values and how many documents hold each**, plus how many
  documents have no value (the "Sin valor" count). Counts are over the whole project, not narrowed by the other
  conditions. Values are the exact stored canonical texts (never a free-form field).
- ``filter_documents``: the ids of the documents that pass a ``DocumentFilter`` (semantics in
  ``domain.document_filter``: groups OR, attribute conditions AND, values of one attribute OR, "Sin valor" = no stored
  row, exact canonical equality), each document **once**, in the established document-list order (creation time, then
  id). An empty filter returns every document. Memberships and values are read in batches and matched by the pure
  predicate: no query per document.

**Fail closed.** An unknown group or attribute id is ``REFERENCE_NOT_FOUND`` (never ignored), a value that is not the
canonical text of its attribute's type is refused (``domain.attribute_values``), and a stored row that fails its own
validation is an ``IntegrityError``: nothing partial is returned. Errors carry ids, field names and reason tokens, never
a value or a name (PRIVACY_SECURITY P3).

``matching_document_ids(read, criteria)`` is ``filter_documents`` without its own transaction: it reads through a
transaction the caller already opened (SQLite refuses a nested read), so another read query can apply the same filter
in the same snapshot. ``filter_documents`` is a read transaction around it.

``read_document_filter_options(read)`` is likewise ``document_filter_options`` without its own transaction
(Stage A9.2a).

Choices that disappeared are the caller's business: ``include_selected`` adds a selected canonical value that no
document stores any more with count 0, so a dialog can still show it and let the researcher uncheck it.
``ambiguous_values`` flags stored texts that a person could take for one another; it only labels, it never changes a
stored or compared value.
"""

import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from aspicioqda.app.session import ProjectSession, session_store
from aspicioqda.domain.attribute_values import AttributeType, attribute_type, parse_number
from aspicioqda.domain.document_filter import DocumentFilter, check_condition_values, matches
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import AttributeId, DocumentGroupId, DocumentId
from aspicioqda.storage import repo
from aspicioqda.storage.repo import Reader


@dataclass(frozen=True, slots=True)
class GroupChoice:
    """A group the filter can select: its id, current name and how many documents belong to it."""

    group_id: DocumentGroupId
    name: str
    member_count: int


@dataclass(frozen=True, slots=True)
class ValueChoice:
    """One stored canonical value and how many documents hold it (0 for a selected value nobody holds any more)."""

    value: str
    count: int


@dataclass(frozen=True, slots=True)
class AttributeChoices:
    """An attribute the filter can select: its distinct stored values (type order) and the documents without a value."""

    attribute_id: AttributeId
    name: str
    value_type: AttributeType
    values: tuple[ValueChoice, ...]
    missing_count: int


@dataclass(frozen=True, slots=True)
class DocumentFilterOptions:
    """Everything the filter dialog offers, read in one transaction. Groups and attributes by creation time, then id
    (the window sorts with locale collation); values in the order of their type (see ``_value_order``)."""

    document_count: int
    groups: tuple[GroupChoice, ...]
    attributes: tuple[AttributeChoices, ...]

    @property
    def group_ids(self) -> frozenset[DocumentGroupId]:
        return frozenset(group.group_id for group in self.groups)

    @property
    def attribute_ids(self) -> frozenset[AttributeId]:
        return frozenset(attribute.attribute_id for attribute in self.attributes)

    def rules_out_documents(self, criteria: DocumentFilter) -> bool:
        """Prove an empty scope from this complete read, for already validated criteria.

        Global counts cannot prove that a positive result still matches. A group union with no members or an
        attribute condition with no possible alternatives can rule out every document.
        """
        if criteria.group_ids:
            empty_groups = {group.group_id for group in self.groups if group.member_count == 0}
            if criteria.group_ids <= empty_groups:
                return True
        attributes = {attribute.attribute_id: attribute for attribute in self.attributes}
        for condition in criteria.conditions:
            attribute = attributes.get(condition.attribute_id)
            if attribute is None or attribute.missing_count < 0:
                continue
            if any(choice.count < 0 for choice in attribute.values):
                continue
            if sum(choice.count for choice in attribute.values) + attribute.missing_count != self.document_count:
                continue
            if condition.include_missing and attribute.missing_count:
                continue
            if not any(choice.count and choice.value in condition.values for choice in attribute.values):
                return True
        return False


@dataclass(frozen=True, slots=True)
class FilteredDocuments:
    """The reply to a filter: the criteria it answers, the matching document ids (once each, in list order) and how
    many documents the project has in all (read in the same transaction)."""

    criteria: DocumentFilter
    document_ids: tuple[DocumentId, ...]
    total: int


# --- queries --------------------------------------------------------------------------------------------------------


def document_filter_options(session: ProjectSession) -> DocumentFilterOptions:
    """The groups and attributes the filter can use, with counts, in one read transaction."""
    store, _author = session_store(session)
    with store.read() as read:
        return read_document_filter_options(read)


def read_document_filter_options(read: Reader) -> DocumentFilterOptions:
    """``document_filter_options`` without its own transaction: the same result, read through a transaction the
    **caller** already opened (SQLite refuses a nested read), so another read query (the A9.2 retrieval-filter options)
    sees the options and its own data in one snapshot. It never opens, commits or ends a transaction and writes nothing;
    the rules, counts, order and errors are exactly those of ``document_filter_options``."""
    document_count = len(repo.list_documents(read))
    groups = repo.list_document_groups(read)
    member_counts: dict[str, int] = {}
    for group_id, _document_id in repo.list_group_memberships(read):
        member_counts[group_id] = member_counts.get(group_id, 0) + 1
    attributes = repo.list_attributes(read)
    stored: dict[str, list[ValueChoice]] = {}
    for entry in repo.list_attribute_value_counts(read):
        stored.setdefault(entry.attribute_id, []).append(ValueChoice(entry.value, entry.count))
    choices: list[AttributeChoices] = []
    for attribute in attributes:
        kind = attribute_type(attribute.value_type)
        values = tuple(_value_order(kind, stored.get(attribute.id, [])))
        with_value = sum(choice.count for choice in values)  # at most one value per document and attribute
        choices.append(AttributeChoices(attribute.id, attribute.name, kind, values, document_count - with_value))
    return DocumentFilterOptions(
        document_count,
        tuple(GroupChoice(group.id, group.name, member_counts.get(group.id, 0)) for group in groups),
        tuple(choices),
    )


def filter_documents(session: ProjectSession, criteria: DocumentFilter) -> FilteredDocuments:
    """The documents that pass ``criteria``, once each, in list order. See the module docstring for the failures."""
    _require_criteria(criteria)
    store, _author = session_store(session)
    with store.read() as read:
        return matching_document_ids(read, criteria)


def matching_document_ids(read: Reader, criteria: DocumentFilter) -> FilteredDocuments:
    """The documents that pass ``criteria``, read through a transaction the **caller** already opened.

    This is ``filter_documents`` without its own transaction, so that another read query (the A9 retrieval) can apply
    the same filter inside **its** read transaction and see one consistent snapshot. SQLite refuses a nested read,
    so the helper never opens, commits or ends a transaction; it only reads through ``read`` (a ``ReadTransaction``,
    or the ``WriteTransaction`` of a command that must check the same state) and writes nothing.

    The rules, errors, order and result are exactly those of ``filter_documents``: an unknown group or attribute id is
    ``REFERENCE_NOT_FOUND``, a value that is not the canonical text of its attribute's type is refused, a stored row
    that fails its own validation is an ``IntegrityError``, an empty filter returns every document, and each matching
    document appears once in the document-list order. ``FilteredDocuments.total`` counts every document read in the
    same transaction. Memberships and values are read in batches, so the number of statements does not depend on the
    number of documents.
    """
    _require_criteria(criteria)
    known_groups = {group.id for group in repo.list_document_groups(read)}
    for group_id in sorted(criteria.group_ids):
        if group_id not in known_groups:
            raise ValidationError(
                ErrorCode.REFERENCE_NOT_FOUND,
                entity_ids=(group_id,),
                detail={"entity": "document_group", "reason": "unknown"},
            )
    types = {attribute.id: attribute_type(attribute.value_type) for attribute in repo.list_attributes(read)}
    check_condition_values(criteria, types)
    ids = tuple(document.id for document in repo.list_documents(read))
    if criteria.is_empty:
        return FilteredDocuments(criteria, ids, len(ids))
    wanted_groups = criteria.group_ids
    memberships: dict[DocumentId, set[str]] = {}
    if wanted_groups:
        for group_id, document_id in repo.list_group_memberships(read):
            if group_id in wanted_groups:
                memberships.setdefault(document_id, set()).add(group_id)
    values: dict[DocumentId, dict[AttributeId, str]] = {}
    for stored in repo.list_attribute_values(read, criteria.attribute_ids):
        values.setdefault(stored.document_id, {})[stored.attribute_id] = stored.value
    passing = tuple(
        document_id
        for document_id in ids
        if matches(criteria, memberships.get(document_id, set()), values.get(document_id, {}))
    )
    return FilteredDocuments(criteria, passing, len(ids))


def _require_criteria(criteria: object) -> None:
    """Exactly a ``DocumentFilter``: anything else is refused before a store or a transaction is touched."""
    if type(criteria) is not DocumentFilter:
        raise ValidationError(
            ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "document_filter", "reason": "criteria_type"}
        )


# --- pure helpers ---------------------------------------------------------------------------------------------------


def _value_order(kind: AttributeType, choices: Iterable[ValueChoice]) -> list[ValueChoice]:
    """Choices in the order of their type: numbers by exact decimal value, dates chronologically (their canonical text
    sorts that way), booleans true then false, text by code points (the window re-sorts text with locale collation,
    then by code points)."""
    if kind is AttributeType.NUMBER:
        return sorted(choices, key=lambda choice: parse_number(choice.value))  # an exact Decimal, never a float
    if kind is AttributeType.BOOLEAN:
        return sorted(choices, key=lambda choice: choice.value != "true")
    return sorted(choices, key=lambda choice: choice.value)


def include_selected(options: DocumentFilterOptions, criteria: DocumentFilter) -> DocumentFilterOptions:
    """``options`` plus, for each selected value that no document stores any more, a choice with count 0.

    A selection is never dropped because its value vanished from the stored values: the filter may legitimately match
    nothing, and the researcher must be able to see and uncheck it. Conditions for attributes that are not in
    ``options`` are left alone here (the window removes them explicitly when it learns the attribute is gone).
    """
    selected = {condition.attribute_id: condition.values for condition in criteria.conditions}
    attributes: list[AttributeChoices] = []
    for attribute in options.attributes:
        wanted = selected.get(attribute.attribute_id, frozenset())
        present = {choice.value for choice in attribute.values}
        absent = [ValueChoice(value, 0) for value in wanted - present]
        if absent:
            attribute = AttributeChoices(
                attribute.attribute_id,
                attribute.name,
                attribute.value_type,
                tuple(_value_order(attribute.value_type, [*attribute.values, *absent])),
                attribute.missing_count,
            )
        attributes.append(attribute)
    return DocumentFilterOptions(options.document_count, options.groups, tuple(attributes))


def ambiguity_key(text: str) -> str:
    """A key under which texts that could look alike meet: compatibility-normalized (so NFC and NFD spellings, no-break
    and ideographic spaces, full-width forms and ligatures coincide), without control and format characters (zero-width
    space and joiners, soft hyphen) and with white space collapsed and trimmed. Used only to *flag* choices; stored
    and compared values are never touched. It does not claim to detect every visually identical sequence."""
    folded = unicodedata.normalize("NFKC", text)
    visible = "".join(char for char in folded if unicodedata.category(char) not in {"Cc", "Cf"} or char.isspace())
    return " ".join(visible.split())


def ambiguous_values(values: Iterable[str], display: Callable[[str], str] | None = None) -> frozenset[str]:
    """The distinct ``values`` that share their ``ambiguity_key`` (or, if given, their displayed text) with another
    distinct value: the dialog adds their code points to the label."""
    distinct = list(dict.fromkeys(values))
    by_key: dict[tuple[str, str], list[str]] = {}
    for value in distinct:
        shown = display(value) if display is not None else value
        by_key.setdefault(("key", ambiguity_key(value)), []).append(value)
        by_key.setdefault(("shown", shown), []).append(value)
    return frozenset(value for group in by_key.values() if len(group) > 1 for value in group)
