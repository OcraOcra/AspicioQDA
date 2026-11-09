"""Document groups and their membership: queries and commands (Stage A7.3; schema v2).

Groups are **flat** named sets of documents; a document belongs to any number of groups or none; deleting a group
deletes its memberships, never its documents. Nothing here touches revisions, quotations, codings or source bytes,
and nothing here is retrieval or attributes (A7.4, A9).

**Queries** run in one read transaction (``PRAGMA query_only``), in deterministic order: groups by creation time then id
(the UI sorts with locale collation), the members of a group in the documents' own listing order.

**Commands** each validate, then write in exactly one transaction through the single writer (ARCHITECTURE section 3):

- ``create_document_group``: no backup (nothing existing is overwritten);
- ``edit_document_group``: the caller's view of the group (name, description, modification time) is checked first; a
  changed name or description takes the mandatory verified pre-change backup; a request that changes nothing writes
  nothing and takes no backup;
- ``set_group_members``: replaces the member set; the caller's view of the current set is checked; adding documents
  only takes no backup, **any removal** (also in a command that adds as well) takes the mandatory backup; no change, no
  write;
- ``delete_document_group``: the caller's view, including the member count, is checked (and again inside the
  transaction); the mandatory backup comes first; exactly the group and its memberships go.

If the backup cannot be reused or created the command is refused and nothing changes (``pre_change_backup``).

**Name policy** (``domain.groups``): 1 to 128 code points, not whitespace-only, no U+0000 or lone surrogate, stored
exactly (no trimming, no normalization; NFC and NFD are different names), unique by exact text. An application rule:
the schema only requires a non-empty name. Errors hold codes, reason tokens and ids, never names.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from aspicioqda.app.session import BackupOutcome, ProjectSession, session_store
from aspicioqda.domain.errors import ErrorCode, StorageError, ValidationError
from aspicioqda.domain.groups import check_group_name
from aspicioqda.domain.ids import DocumentGroupId, DocumentId, new_id, parse_id
from aspicioqda.domain.records import DocumentGroup, utc_now
from aspicioqda.storage import repo


@dataclass(frozen=True, slots=True)
class GroupMember:
    """A document in a group: its id and name (read in the same transaction as the group)."""

    document_id: DocumentId
    name: str


@dataclass(frozen=True, slots=True)
class DocumentGroupView:
    """A group as stored, with its members: the caller's view, which the edit, member and delete commands check."""

    group_id: DocumentGroupId
    name: str
    description: str
    modified_at: str
    members: tuple[GroupMember, ...]

    @property
    def member_count(self) -> int:
        return len(self.members)

    @property
    def member_ids(self) -> tuple[DocumentId, ...]:
        return tuple(member.document_id for member in self.members)


@dataclass(frozen=True, slots=True)
class GroupChange:
    """A group edit (content-free): whether anything changed and the backup used (``None`` if none was taken)."""

    group_id: DocumentGroupId
    changed: bool
    backup: BackupOutcome | None


@dataclass(frozen=True, slots=True)
class MembershipChange:
    """A membership replacement: how many documents were added and removed, and the backup used."""

    group_id: DocumentGroupId
    added: int
    removed: int
    backup: BackupOutcome | None


@dataclass(frozen=True, slots=True)
class GroupDeletion:
    """A group deletion: how many memberships went with it (documents are never deleted), and the backup used."""

    group_id: DocumentGroupId
    removed_memberships: int
    backup: BackupOutcome


# --- queries --------------------------------------------------------------------------------------------------------


def document_groups(session: ProjectSession) -> tuple[DocumentGroupView, ...]:
    """Every group with its members, in one read transaction: groups by creation time then id; each group's members
    in the documents' listing order (creation time, then id)."""
    store, _author = session_store(session)
    with store.read() as read:
        documents = repo.list_documents(read)
        order = {document.id: position for position, document in enumerate(documents)}
        names = {document.id: document.name for document in documents}
        members: dict[DocumentGroupId, list[DocumentId]] = {}
        for group_id, document_id in repo.list_group_memberships(read):
            members.setdefault(group_id, []).append(document_id)
        return tuple(_view(group, members.get(group.id, []), order, names) for group in repo.list_document_groups(read))


def _view(
    group: DocumentGroup, member_ids: list[DocumentId], order: dict[DocumentId, int], names: dict[DocumentId, str]
) -> DocumentGroupView:
    ordered = sorted(member_ids, key=lambda document_id: (order.get(document_id, len(order)), document_id))
    return DocumentGroupView(
        group.id,
        group.name,
        group.description,
        group.modified_at,
        tuple(GroupMember(document_id, names.get(document_id, "")) for document_id in ordered),
    )


# --- commands -------------------------------------------------------------------------------------------------------


def create_document_group(session: ProjectSession, name: str, *, description: str = "") -> DocumentGroupId:
    """A new, empty group. The name follows the policy of ``domain.groups`` and must be unique (exact code points)."""
    check_group_name(name)
    store, author = session_store(session)
    now = utc_now()
    group = DocumentGroup(DocumentGroupId(new_id()), name, description, now, author, now, author)
    with store.transaction() as tx:
        repo.insert_document_group(tx, group)
    return group.id


def edit_document_group(
    session: ProjectSession, group_id: DocumentGroupId, *, expected: DocumentGroupView, name: str, description: str
) -> GroupChange:
    """Rename a group and set its description. ``expected`` is the caller's view: if the stored group differs (another
    edit, or it is gone) the request is refused (``REFERENCE_NOT_FOUND``, ``reason=changed``) before any backup or
    write. An invalid or duplicate name is refused the same way. Overwriting the old values cannot be undone, so the
    verified pre-change backup is reused or created first; if that fails nothing changes. Members are not touched."""
    check_group_name(name)
    store, author = session_store(session)
    with store.read() as read:
        stored = repo.get_document_group(read, group_id)
        if (
            stored is None
            or expected.group_id != group_id
            or (stored.name, stored.description, stored.modified_at)
            != (expected.name, expected.description, expected.modified_at)
        ):
            raise _changed(group_id)
        if (stored.name, stored.description) == (name, description):
            return GroupChange(group_id, False, None)
        updated = replace(stored, name=name, description=description, modified_at=utc_now(), modified_by=author)
        repo.check_group_change(read, updated)
    backup = _backup(session)
    with store.transaction() as tx:
        repo.update_document_group(tx, updated, expected_modified_at=stored.modified_at)
    return GroupChange(group_id, True, backup)


def set_group_members(
    session: ProjectSession,
    group_id: DocumentGroupId,
    *,
    expected_members: Sequence[DocumentId],
    members: Sequence[DocumentId],
) -> MembershipChange:
    """Make ``members`` (a set: repeated ids count once) the exact member set of the group.

    ``expected_members`` is the caller's view of the current set; if the stored set differs the request is refused
    (``REFERENCE_NOT_FOUND``, ``reason=members_changed``) before any backup or write, and so is an unknown group or
    document. Only adding documents takes no backup; any removal (even together with additions) takes the mandatory
    verified backup first, and if it fails nothing changes. The replacement is one transaction: all of it or none."""
    store, author = session_store(session)
    wanted = _document_ids(members)
    with store.read() as read:
        if repo.get_document_group(read, group_id) is None:
            raise _changed(group_id)
        current = set(repo.list_group_member_ids(read, group_id))
        if current != set(_document_ids(expected_members)):
            raise ValidationError(
                ErrorCode.REFERENCE_NOT_FOUND,
                entity_ids=(group_id,),
                detail={"entity": "document_group", "reason": "members_changed"},
            )
        known = {document.id for document in repo.list_documents(read)}
        for document_id in sorted(set(wanted) - known):
            raise ValidationError(
                ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(document_id,), detail={"entity": "document"}
            )
    if set(wanted) == current:
        return MembershipChange(group_id, 0, 0, None)
    backup = _backup(session) if current - set(wanted) else None
    with store.transaction() as tx:
        added, removed = repo.replace_group_members(
            tx, group_id, expected=tuple(current), desired=wanted, created_at=utc_now(), created_by=author
        )
    return MembershipChange(group_id, len(added), len(removed), backup)


def delete_document_group(
    session: ProjectSession, group_id: DocumentGroupId, *, expected: DocumentGroupView
) -> GroupDeletion:
    """Delete a group and its memberships (never its documents). ``expected`` is the caller's view, including the
    number of members the confirmation reported: a stored group that differs (name, description, modification time or
    member set) is refused before any backup (``REFERENCE_NOT_FOUND``, ``reason=changed``), and the group and the count
    are checked again inside the transaction. The mandatory verified backup comes first; if it fails nothing changes."""
    store, _author = session_store(session)
    with store.read() as read:
        stored = repo.get_document_group(read, group_id)
        if (
            stored is None
            or expected.group_id != group_id
            or (stored.name, stored.description, stored.modified_at)
            != (expected.name, expected.description, expected.modified_at)
            or set(repo.list_group_member_ids(read, group_id)) != set(expected.member_ids)
        ):
            raise _changed(group_id)
    backup = _backup(session)
    with store.transaction() as tx:
        removed = repo.delete_document_group(
            tx, group_id, expected_modified_at=stored.modified_at, expected_members=expected.member_count
        )
    return GroupDeletion(group_id, removed, backup)


# --- helpers --------------------------------------------------------------------------------------------------------


def _changed(group_id: DocumentGroupId) -> ValidationError:
    return ValidationError(
        ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(group_id,), detail={"entity": "document_group", "reason": "changed"}
    )


def _document_ids(values: Sequence[DocumentId]) -> tuple[DocumentId, ...]:
    """The distinct, canonical document ids (first occurrence kept); anything else is refused, never repaired."""
    result: dict[DocumentId, None] = {}
    for value in values:
        try:
            canonical = parse_id(value) if type(value) is str else None
        except ValueError:
            canonical = None
        if canonical is None or canonical != value:
            raise ValidationError(
                ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "document_id", "reason": "id_format"}
            )
        result[value] = None
    return tuple(result)


def _backup(session: ProjectSession) -> BackupOutcome:
    """The mandatory verified backup of the current state (ADR-004, destructive commands); a failure refuses the
    command, so nothing is written (same pattern as ``remove_coding`` and ``edit_code``)."""
    try:
        return session.ensure_pre_destructive_backup()
    except StorageError as exc:
        raise StorageError(exc.code, detail={"reason": "pre_change_backup"}) from None
