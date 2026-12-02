"""Domain records of the M1 entities (DATA_MODEL §1 and §2.1): frozen, typed, validated, never normalized.

Records validate their values and never change them: names, descriptions, comments and research text are kept
exactly as given, with no Unicode normalization, trimming, case change or line-ending conversion. Every text value
must be free of U+0000 and lone surrogates, which cannot be stored faithfully (DATA_MODEL §2.1). NFD sequences,
astral characters, ZWJ sequences, noncharacters, private-use characters and an interior U+FEFF are ordinary text.

A source revision proves its own consistency: its digests are recomputed from its bytes and text, and its length is
counted, so a record with a misleading digest or length cannot be built. ``validate()`` repeats every check; the
repository calls it again before writing, so a record changed with ``object.__setattr__`` is still caught.

Errors carry a field name and a reason token, never the value. No I/O, no SQLite, no Qt.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, Literal, NewType, Protocol, get_args

from aspicioqda.domain.attribute_values import attribute_type, check_canonical
from aspicioqda.domain.digests import sha256_bytes, sha256_text
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import (
    AttributeId,
    AuthorId,
    CodeId,
    CodingId,
    DocumentGroupId,
    DocumentId,
    MemoId,
    ProjectId,
    QuotationId,
    RevisionId,
    parse_id,
)
from aspicioqda.domain.offsets import CpRange

#: UTC timestamp text with millisecond precision, e.g. ``2026-11-04T09:15:00.250Z`` (DATA_MODEL §2.1).
Timestamp = NewType("Timestamp", str)

SourceFormat = Literal["txt", "md", "docx"]
EolStyle = Literal["LF", "CRLF", "CR", "mixed", "none"]
MemoTargetKind = Literal["document", "quotation", "code"]

_TIMESTAMP: Final = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z")
_SHA256: Final = re.compile(r"[0-9a-f]{64}")
_COLOR: Final = re.compile(r"#[0-9a-f]{6}")
_ENCODING: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_EXTRACTOR: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/+-]{0,63}")
_SOURCE_FORMATS: Final = frozenset(get_args(SourceFormat))
_EOL_STYLES: Final = frozenset(get_args(EolStyle))


def format_timestamp(moment: datetime) -> Timestamp:
    """The timestamp text of an aware ``datetime``, converted to UTC and truncated to milliseconds."""
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("timestamps need an aware datetime")
    utc = moment.astimezone(UTC)
    return Timestamp(
        f"{utc.year:04d}-{utc.month:02d}-{utc.day:02d}T{utc.hour:02d}:{utc.minute:02d}:{utc.second:02d}"
        f".{utc.microsecond // 1000:03d}Z"
    )


def utc_now() -> Timestamp:
    """The current time as a timestamp."""
    return format_timestamp(datetime.now(UTC))


def parse_timestamp(text: str, *, field: str = "timestamp") -> Timestamp:
    """Accept exactly the stored timestamp form with a real calendar date and time; nothing is repaired."""
    if type(text) is not str or _TIMESTAMP.fullmatch(text) is None:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": field, "reason": "timestamp_format"})
    try:
        moment = datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)
    except ValueError:
        raise ValidationError(
            ErrorCode.CONSTRAINT_VIOLATION, detail={"field": field, "reason": "timestamp_value"}
        ) from None
    if format_timestamp(moment) != text:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": field, "reason": "timestamp_value"})
    return Timestamp(text)


# --- field checks ---------------------------------------------------------------------------------------------------


def _invalid(field: str, reason: str, code: ErrorCode = ErrorCode.CONSTRAINT_VIOLATION) -> ValidationError:
    return ValidationError(code, detail={"field": field, "reason": reason})


def _check_text(value: str, *, field: str, allow_empty: bool) -> None:
    if type(value) is not str:
        raise _invalid(field, "not_text", ErrorCode.INVALID_TEXT_VALUE)
    if not value and not allow_empty:
        raise _invalid(field, "empty")
    if "\x00" in value:
        raise _invalid(field, "nul_character", ErrorCode.INVALID_TEXT_VALUE)
    if any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise _invalid(field, "lone_surrogate", ErrorCode.INVALID_TEXT_VALUE)


def _check_id(value: str | None, *, field: str, optional: bool = False) -> None:
    """Ids inside records are already canonical (``new_id`` or ``parse_id``); other text is refused, not repaired."""
    if value is None and optional:
        return
    try:
        canonical = parse_id(value) if type(value) is str else None
    except ValueError:
        canonical = None
    if canonical is None or canonical != value:
        raise _invalid(field, "id_format")


def _check_int(value: int, *, field: str, minimum: int) -> None:
    if type(value) is not int:  # bool is an int subclass and is refused
        raise _invalid(field, "not_integer")
    if value < minimum:
        raise _invalid(field, "out_of_range")


def _check_bool(value: bool, *, field: str) -> None:
    if type(value) is not bool:
        raise _invalid(field, "not_boolean")


def _check_token(value: str, pattern: re.Pattern[str], *, field: str) -> None:
    if type(value) is not str or pattern.fullmatch(value) is None:
        raise _invalid(field, "format")


class _Audited(Protocol):
    """The four audit fields shared by editable entities."""

    @property
    def created_at(self) -> str: ...
    @property
    def created_by(self) -> str: ...
    @property
    def modified_at(self) -> str: ...
    @property
    def modified_by(self) -> str: ...


def _check_audit(record: _Audited) -> None:
    parse_timestamp(record.created_at, field="created_at")
    _check_id(record.created_by, field="created_by")
    parse_timestamp(record.modified_at, field="modified_at")
    _check_id(record.modified_by, field="modified_by")


# --- records --------------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Author:
    """The local user identity used for attribution (DATA_MODEL §1)."""

    id: AuthorId
    display_name: str

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        _check_id(self.id, field="id")
        _check_text(self.display_name, field="display_name", allow_empty=False)


@dataclass(frozen=True, slots=True)
class ProjectInfo:
    """The one ``project_info`` row (DATA_MODEL §1)."""

    id: ProjectId
    name: str
    description: str
    created_at: Timestamp
    created_by: AuthorId
    modified_at: Timestamp
    modified_by: AuthorId

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        _check_id(self.id, field="id")
        _check_text(self.name, field="name", allow_empty=False)
        _check_text(self.description, field="description", allow_empty=True)
        parse_timestamp(self.created_at, field="created_at")
        parse_timestamp(self.modified_at, field="modified_at")
        _check_id(self.created_by, field="created_by")
        _check_id(self.modified_by, field="modified_by")


@dataclass(frozen=True, slots=True)
class Document:
    """A source in the corpus. Its text lives in its revisions (ADR-005)."""

    id: DocumentId
    name: str
    description: str
    created_at: Timestamp
    created_by: AuthorId
    modified_at: Timestamp
    modified_by: AuthorId

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        _check_id(self.id, field="id")
        _check_text(self.name, field="name", allow_empty=False)
        _check_text(self.description, field="description", allow_empty=True)
        _check_audit(self)


@dataclass(frozen=True, slots=True)
class SourceRevision:
    """Immutable content of a document: original bytes and canonical text with their records (ADR-003/005/007).

    ``text`` is canonical text (ADR-003) and is stored exactly; this record never canonicalizes. It checks only facts
    that can be proven from its own fields: both digests, the code-point length, the absence of U+0000, lone
    surrogates and CR (canonical text uses LF only), and the format records.
    """

    id: RevisionId
    document_id: DocumentId
    seq: int
    original_bytes: bytes
    original_sha256: str
    original_filename: str
    source_format: SourceFormat
    extractor_version: str | None
    encoding: str
    had_bom: bool
    eol_style: EolStyle
    text: str
    text_sha256: str
    cp_length: int
    nfc_stable: bool
    created_at: Timestamp

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        _check_id(self.id, field="id")
        _check_id(self.document_id, field="document_id")
        _check_int(self.seq, field="seq", minimum=1)
        if type(self.original_bytes) is not bytes:
            raise _invalid("original_bytes", "not_bytes")
        _check_token(self.original_sha256, _SHA256, field="original_sha256")
        if sha256_bytes(self.original_bytes) != self.original_sha256:
            raise _invalid("original_sha256", "does_not_match", ErrorCode.DIGEST_MISMATCH)
        _check_text(self.original_filename, field="original_filename", allow_empty=False)
        if self.original_filename in {".", ".."} or "/" in self.original_filename or "\\" in self.original_filename:
            raise _invalid("original_filename", "not_a_bare_name")
        if self.source_format not in _SOURCE_FORMATS:
            raise _invalid("source_format", "unknown")
        if self.extractor_version is None:
            if self.source_format == "docx":
                raise _invalid("extractor_version", "required_for_docx")
        else:
            _check_token(self.extractor_version, _EXTRACTOR, field="extractor_version")
            if self.source_format != "docx":
                raise _invalid("extractor_version", "only_for_docx")
        _check_token(self.encoding, _ENCODING, field="encoding")
        _check_bool(self.had_bom, field="had_bom")
        if self.eol_style not in _EOL_STYLES:
            raise _invalid("eol_style", "unknown")
        _check_text(self.text, field="text", allow_empty=True)
        if "\r" in self.text:
            raise _invalid("text", "carriage_return_in_canonical_text")
        _check_token(self.text_sha256, _SHA256, field="text_sha256")
        if sha256_text(self.text) != self.text_sha256:
            raise _invalid("text_sha256", "does_not_match", ErrorCode.DIGEST_MISMATCH)
        _check_int(self.cp_length, field="cp_length", minimum=0)
        if self.cp_length != len(self.text):
            raise _invalid("cp_length", "does_not_match")
        _check_bool(self.nfc_stable, field="nfc_stable")
        parse_timestamp(self.created_at, field="created_at")


@dataclass(frozen=True, slots=True)
class Quotation:
    """An exact passage of one revision: ``anchor`` is ``[start, end)`` in code points, bound to the revision's id
    and text digest (ADR-002). ``text_snapshot`` is a verification copy of that slice.

    The record checks what it can by itself (ids, the snapshot length equals the range length, text values); that
    the range lies within the revision and the snapshot equals the stored slice is checked against the stored revision
    by the repository. Ranges that split a grapheme cluster are valid.
    """

    id: QuotationId
    document_id: DocumentId
    anchor: CpRange
    text_snapshot: str
    comment: str
    created_at: Timestamp
    created_by: AuthorId
    modified_at: Timestamp
    modified_by: AuthorId

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        _check_id(self.id, field="id")
        _check_id(self.document_id, field="document_id")
        if type(self.anchor) is not CpRange:
            raise _invalid("anchor", "not_a_code_point_range")
        _check_id(self.anchor.revision_id, field="revision_id")
        # Re-run the range's own checks, in case the frozen value was altered after construction.
        try:
            CpRange(self.anchor.revision_id, self.anchor.text_sha256, self.anchor.start, self.anchor.end)
        except ValueError:
            raise _invalid("anchor", "invalid_range") from None
        _check_text(self.text_snapshot, field="text_snapshot", allow_empty=False)
        if len(self.text_snapshot) != self.anchor.length:
            raise _invalid("text_snapshot", "length_does_not_match_range")
        _check_text(self.comment, field="comment", allow_empty=True)
        _check_audit(self)


@dataclass(frozen=True, slots=True)
class Code:
    """A codebook concept in an adjacency-list hierarchy (DATA_MODEL §1)."""

    id: CodeId
    parent_id: CodeId | None
    name: str
    color: str | None
    description: str
    is_codable: bool
    created_at: Timestamp
    created_by: AuthorId
    modified_at: Timestamp
    modified_by: AuthorId

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        _check_id(self.id, field="id")
        _check_id(self.parent_id, field="parent_id", optional=True)
        if self.parent_id == self.id:
            raise _invalid("parent_id", "self_parent")
        _check_text(self.name, field="name", allow_empty=False)
        if self.color is not None:
            _check_token(self.color, _COLOR, field="color")
        _check_text(self.description, field="description", allow_empty=True)
        _check_bool(self.is_codable, field="is_codable")
        _check_audit(self)


@dataclass(frozen=True, slots=True)
class Coding:
    """The assignment of one code to one quotation; it has its own id (DATA_MODEL §1)."""

    id: CodingId
    quotation_id: QuotationId
    code_id: CodeId
    created_at: Timestamp
    created_by: AuthorId

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        _check_id(self.id, field="id")
        _check_id(self.quotation_id, field="quotation_id")
        _check_id(self.code_id, field="code_id")
        parse_timestamp(self.created_at, field="created_at")
        _check_id(self.created_by, field="created_by")


@dataclass(frozen=True, slots=True)
class DocumentGroup:
    """A named, flat set of documents (schema v2; DATA_MODEL section 2.3). Membership is stored apart from the group.

    The record checks only what the schema checks (a non-empty name, text without U+0000 or lone surrogates); the
    application's name policy (``domain.groups``) belongs to the commands, not to the record.
    """

    id: DocumentGroupId
    name: str
    description: str
    created_at: Timestamp
    created_by: AuthorId
    modified_at: Timestamp
    modified_by: AuthorId

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        _check_id(self.id, field="id")
        _check_text(self.name, field="name", allow_empty=False)
        _check_text(self.description, field="description", allow_empty=True)
        _check_audit(self)


@dataclass(frozen=True, slots=True)
class Attribute:
    """A typed document attribute defined for the project (schema v2; DATA_MODEL section 2.3).

    The record checks what the schema checks (a non-empty name, text without U+0000 or lone surrogates, one of the four
    value types); the application's name policy (``domain.attributes``) belongs to the commands, not to the record.
    The type never changes after creation (the command has no way to change it).
    """

    id: AttributeId
    name: str
    value_type: str
    description: str
    created_at: Timestamp
    created_by: AuthorId
    modified_at: Timestamp
    modified_by: AuthorId

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        _check_id(self.id, field="id")
        _check_text(self.name, field="name", allow_empty=False)
        attribute_type(self.value_type)
        _check_text(self.description, field="description", allow_empty=True)
        _check_audit(self)


@dataclass(frozen=True, slots=True)
class DocumentAttributeValue:
    """One document's value of one attribute: canonical text of the attribute's type (``domain.attribute_values``).

    A missing value is the absence of this record, never an empty text or ``false``.
    """

    document_id: DocumentId
    attribute_id: AttributeId
    value_type: str
    value: str
    created_at: Timestamp
    created_by: AuthorId
    modified_at: Timestamp
    modified_by: AuthorId

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        _check_id(self.document_id, field="document_id")
        _check_id(self.attribute_id, field="attribute_id")
        check_canonical(self.value_type, self.value)
        _check_audit(self)


@dataclass(frozen=True, slots=True)
class Memo:
    """Analytic writing (schema v3; DATA_MODEL §1 and §2.3).

    The record checks only what the schema checks (non-empty title, text without U+0000 or lone surrogates, canonical
    UUIDs and UTC millisecond timestamps, stored verbatim with no trimming or Unicode normalization). Application-level
    title policy (``domain.memos``) belongs to the commands, not to the record.
    """

    id: MemoId
    title: str
    body: str
    created_at: Timestamp
    created_by: AuthorId
    modified_at: Timestamp
    modified_by: AuthorId

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        _check_id(self.id, field="id")
        _check_text(self.title, field="title", allow_empty=False)
        _check_text(self.body, field="body", allow_empty=True)
        _check_audit(self)


@dataclass(frozen=True, slots=True)
class MemoLink:
    """An association between one memo and exactly one target entity: document, quotation or code (schema v3)."""

    memo_id: MemoId
    document_id: DocumentId | None
    quotation_id: QuotationId | None
    code_id: CodeId | None
    created_at: Timestamp
    created_by: AuthorId

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        _check_id(self.memo_id, field="memo_id")
        _check_id(self.document_id, field="document_id", optional=True)
        _check_id(self.quotation_id, field="quotation_id", optional=True)
        _check_id(self.code_id, field="code_id", optional=True)
        targets = sum(target is not None for target in (self.document_id, self.quotation_id, self.code_id))
        if targets == 0:
            raise _invalid("target", "missing_target")
        if targets > 1:
            raise _invalid("target", "multiple_targets")
        parse_timestamp(self.created_at, field="created_at")
        _check_id(self.created_by, field="created_by")

    @property
    def target_kind(self) -> MemoTargetKind:
        """Which entity kind this link points to."""
        if self.document_id is not None:
            return "document"
        if self.quotation_id is not None:
            return "quotation"
        if self.code_id is not None:
            return "code"
        raise _invalid("target", "missing_target")  # pragma: no cover - validate() guarantees one target

    @property
    def target_id(self) -> DocumentId | QuotationId | CodeId:
        """The canonical identifier of the single linked target."""
        if self.document_id is not None:
            return self.document_id
        if self.quotation_id is not None:
            return self.quotation_id
        if self.code_id is not None:
            return self.code_id
        raise _invalid("target", "missing_target")  # pragma: no cover - validate() guarantees one target
