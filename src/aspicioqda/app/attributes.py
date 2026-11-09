"""Typed document attributes: queries and commands (Stage A7.4; schema v2).

An attribute definition belongs to the project: a name, a description and one of four value types (``text``,
``number``, ``date``, ``boolean``) that **never changes** after creation, also while no document has a value. A value
belongs to one document and one attribute; a document has at most one value per attribute, and **a missing value is the
absence of a row**, never an empty text or ``false``. Stored values are the canonical text of their type
(``domain.attribute_values``, the single validator): nothing is rounded, trimmed, normalized or reformatted here, and
a non-canonical value is refused, never repaired. Nothing here touches documents, revisions, quotations, codings,
groups or source bytes; deleting a definition deletes only its values. Filters by attribute (A9) are not part of this.

**Queries** run in one read transaction (``PRAGMA query_only``): ``attribute_definitions`` (creation time, then id; the
UI sorts with locale collation) with how many documents hold a value of each, and ``document_attributes`` (every
definition with this document's value or ``None``, in the same order).

**Commands** each validate, then write in exactly one transaction through the single writer (ARCHITECTURE section 3):

- ``create_attribute``: no backup (nothing existing is overwritten);
- ``edit_attribute``: the caller's view (name, description, type, modification time) is checked first; a changed name or
  description takes the mandatory verified pre-change backup; a request that changes nothing writes nothing and takes
  no backup. There is no parameter for the type: it cannot be changed;
- ``delete_attribute``: the caller's view, including how many values the confirmation reported, is checked (and again
  inside the transaction); the mandatory backup comes first; exactly the definition and its values go;
- ``set_document_attributes``: a batch of value changes for one document in one transaction (one backup at most per
  save, never one per field). The caller's view of the document's values is checked before the backup and again inside
  the transaction (``REFERENCE_NOT_FOUND``, ``reason=values_changed``), so another change is never overwritten. Adding
  values to empty fields only takes no backup; **replacing** or **clearing** an assigned value (also in a batch that
  adds as well) takes the mandatory backup. ``None`` clears. All values are validated before anything is written: an
  invalid batch changes nothing.

If the backup cannot be reused or created the command is refused and nothing changes (``pre_change_backup``).

**Name policy** (the one of document groups, ``domain.attributes`` / ``domain.groups``): 1 to 128 code points, not
whitespace-only, no U+0000 or lone surrogate, stored exactly (no trimming, no normalization; NFC and NFD are different
names), unique by exact text. An application rule: the schema only requires a non-empty name. Errors hold codes, reason
tokens and ids, never names or values.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace

from aspicioqda.app.session import BackupOutcome, ProjectSession, session_store
from aspicioqda.domain.attribute_values import AttributeType, attribute_type
from aspicioqda.domain.attributes import check_attribute_name
from aspicioqda.domain.errors import ErrorCode, StorageError, ValidationError
from aspicioqda.domain.ids import AttributeId, DocumentId, new_id, parse_id
from aspicioqda.domain.records import Attribute, utc_now
from aspicioqda.storage import repo


@dataclass(frozen=True, slots=True)
class AttributeDefinition:
    """A definition as stored, with how many documents hold a value: the caller's view, which edit and delete check."""

    attribute_id: AttributeId
    name: str
    value_type: AttributeType
    description: str
    modified_at: str
    value_count: int


@dataclass(frozen=True, slots=True)
class AttributeValueRow:
    """One attribute as seen on one document: its definition and the document's value (``None`` = no value)."""

    attribute_id: AttributeId
    name: str
    value_type: AttributeType
    description: str
    value: str | None


@dataclass(frozen=True, slots=True)
class DocumentAttributes:
    """Every attribute with a document's value, read in one transaction: the caller's view for a value change."""

    document_id: DocumentId
    rows: tuple[AttributeValueRow, ...]

    @property
    def stored(self) -> dict[AttributeId, str]:
        """The assigned values only (attributes without a value are absent), as the commands compare them."""
        return {row.attribute_id: row.value for row in self.rows if row.value is not None}


@dataclass(frozen=True, slots=True)
class AttributeChange:
    """An attribute edit (content-free): whether anything changed and the backup used (``None`` if none was taken)."""

    attribute_id: AttributeId
    changed: bool
    backup: BackupOutcome | None


@dataclass(frozen=True, slots=True)
class AttributeDeletion:
    """An attribute deletion: how many values went with it (documents are never deleted), and the backup used."""

    attribute_id: AttributeId
    removed_values: int
    backup: BackupOutcome


@dataclass(frozen=True, slots=True)
class DocumentValuesChange:
    """A batch of value changes for one document: counts only (never the values), and the backup used if any."""

    document_id: DocumentId
    added: int
    replaced: int
    cleared: int
    backup: BackupOutcome | None

    @property
    def changed(self) -> bool:
        return bool(self.added or self.replaced or self.cleared)


# --- queries --------------------------------------------------------------------------------------------------------


def attribute_definitions(session: ProjectSession) -> tuple[AttributeDefinition, ...]:
    """Every definition with the number of values it holds, in one read transaction (creation time, then id)."""
    store, _author = session_store(session)
    with store.read() as read:
        counts = repo.count_attribute_values(read)
        return tuple(_definition(a, counts.get(a.id, 0)) for a in repo.list_attributes(read))


def document_attributes(session: ProjectSession, document_id: DocumentId) -> DocumentAttributes:
    """Every definition with the value this document has for it, in one read transaction. An unknown document is
    refused (``REFERENCE_NOT_FOUND``)."""
    document_id = _canonical_id(document_id, "document_id")
    store, _author = session_store(session)
    with store.read() as read:
        if repo.get_document(read, document_id) is None:
            raise ValidationError(
                ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(document_id,), detail={"entity": "document"}
            )
        values = {v.attribute_id: v.value for v in repo.list_document_attribute_values(read, document_id)}
        return DocumentAttributes(
            document_id,
            tuple(
                AttributeValueRow(a.id, a.name, attribute_type(a.value_type), a.description, values.get(a.id))
                for a in repo.list_attributes(read)
            ),
        )


def _definition(attribute: Attribute, value_count: int) -> AttributeDefinition:
    return AttributeDefinition(
        attribute.id,
        attribute.name,
        attribute_type(attribute.value_type),
        attribute.description,
        attribute.modified_at,
        value_count,
    )


# --- commands -------------------------------------------------------------------------------------------------------


def create_attribute(
    session: ProjectSession, name: str, value_type: AttributeType | str, *, description: str = ""
) -> AttributeId:
    """A new attribute definition with no values. The name follows the policy of ``domain.attributes`` and must be
    unique (exact code points); the type is one of the four canonical types and can never be changed afterwards."""
    check_attribute_name(name)
    kind = attribute_type(value_type)
    store, author = session_store(session)
    now = utc_now()
    attribute = Attribute(AttributeId(new_id()), name, kind.value, description, now, author, now, author)
    with store.transaction() as tx:
        repo.insert_attribute(tx, attribute)
    return attribute.id


def edit_attribute(
    session: ProjectSession,
    attribute_id: AttributeId,
    *,
    expected: AttributeDefinition,
    name: str,
    description: str,
) -> AttributeChange:
    """Rename an attribute and set its description; its type cannot be changed (there is no parameter for it).

    ``expected`` is the caller's view: if the stored definition differs (another edit, or it is gone) the request is
    refused (``REFERENCE_NOT_FOUND``, ``reason=changed``) before any backup or write. An invalid or duplicate name is
    refused too. Overwriting the old values cannot be undone, so the verified pre-change backup is reused or created
    first; if that fails nothing changes. Values are not touched."""
    check_attribute_name(name)
    store, author = session_store(session)
    with store.read() as read:
        stored = repo.get_attribute(read, attribute_id)
        if (
            stored is None
            or expected.attribute_id != attribute_id
            or (stored.name, stored.description, stored.value_type, stored.modified_at)
            != (expected.name, expected.description, expected.value_type.value, expected.modified_at)
        ):
            raise _changed(attribute_id)
        if (stored.name, stored.description) == (name, description):
            return AttributeChange(attribute_id, False, None)
        updated = replace(stored, name=name, description=description, modified_at=utc_now(), modified_by=author)
        repo.check_attribute_change(read, updated)
    backup = _backup(session)
    with store.transaction() as tx:
        repo.update_attribute(tx, updated, expected_modified_at=stored.modified_at)
    return AttributeChange(attribute_id, True, backup)


def delete_attribute(
    session: ProjectSession, attribute_id: AttributeId, *, expected: AttributeDefinition
) -> AttributeDeletion:
    """Delete an attribute definition and its values (never any document). ``expected`` is the caller's view,
    including the number of values the confirmation reported: a stored definition that differs (name, description,
    type, modification time or value count) is refused before any backup (``REFERENCE_NOT_FOUND``, ``reason=changed``),
    and the definition and the count are checked again inside the transaction. The mandatory verified backup comes
    first; if it fails nothing changes."""
    store, _author = session_store(session)
    with store.read() as read:
        stored = repo.get_attribute(read, attribute_id)
        if (
            stored is None
            or expected.attribute_id != attribute_id
            or (stored.name, stored.description, stored.value_type, stored.modified_at)
            != (expected.name, expected.description, expected.value_type.value, expected.modified_at)
            or repo.count_attribute_values(read).get(attribute_id, 0) != expected.value_count
        ):
            raise _changed(attribute_id)
    backup = _backup(session)
    with store.transaction() as tx:
        removed = repo.delete_attribute(
            tx, attribute_id, expected_modified_at=stored.modified_at, expected_values=expected.value_count
        )
    return AttributeDeletion(attribute_id, removed, backup)


def set_document_attributes(
    session: ProjectSession,
    document_id: DocumentId,
    *,
    expected_values: Mapping[AttributeId, str],
    changes: Mapping[AttributeId, str | None],
) -> DocumentValuesChange:
    """Save several attribute values of one document in one transaction (the whole dialog, one backup at most).

    ``changes`` maps an attribute id to its new canonical value, or to ``None`` to clear it; attributes not listed
    stay as they are. ``expected_values`` is the caller's view of the document's current values (attribute id to
    value, assigned values only, see ``DocumentAttributes.stored``): if the stored values differ the whole request is
    refused (``REFERENCE_NOT_FOUND``, ``reason=values_changed``) before any backup or write, and so is an unknown
    document or attribute and any non-canonical value (the ``domain.attribute_values`` error with the attribute's id):
    an invalid batch changes nothing. Only adding values to empty fields takes no backup; replacing or clearing an
    assigned value (also together with additions) takes the mandatory verified backup first, and if it fails nothing
    changes. The checks are repeated inside the write transaction."""
    document_id = _canonical_id(document_id, "document_id")
    expected = {_canonical_id(k, "attribute_id"): v for k, v in expected_values.items()}
    wanted = {_canonical_id(k, "attribute_id"): v for k, v in changes.items()}
    store, author = session_store(session)
    with store.read() as read:
        plan = repo.plan_document_value_changes(read, document_id, expected=expected, changes=wanted)
    if plan.empty:
        return DocumentValuesChange(document_id, 0, 0, 0, None)
    backup = _backup(session) if plan.destroys_data else None
    with store.transaction() as tx:
        done = repo.replace_document_attribute_values(
            tx, document_id, expected=expected, changes=wanted, now=utc_now(), author=author
        )
    return DocumentValuesChange(document_id, len(done.added), len(done.replaced), len(done.cleared), backup)


# --- helpers --------------------------------------------------------------------------------------------------------


def _changed(attribute_id: AttributeId) -> ValidationError:
    return ValidationError(
        ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(attribute_id,), detail={"entity": "attribute", "reason": "changed"}
    )


def _canonical_id[T: str](value: T, field: str) -> T:
    """The id exactly as given if it is canonical; anything else is refused, never repaired."""
    try:
        canonical = parse_id(value) if type(value) is str else None
    except ValueError:
        canonical = None
    if canonical is None or canonical != value:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": field, "reason": "id_format"})
    return value


def _backup(session: ProjectSession) -> BackupOutcome:
    """The mandatory verified backup of the current state (ADR-004, destructive commands); a failure refuses the
    command, so nothing is written (same pattern as ``remove_coding`` and the group commands)."""
    try:
        return session.ensure_pre_destructive_backup()
    except StorageError as exc:
        raise StorageError(exc.code, detail={"reason": "pre_change_backup"}) from None
